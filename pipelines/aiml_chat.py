"""Deterministic, extractive chat over the local document index."""

from __future__ import annotations

import json
import math
import re
import unicodedata
import uuid
from pathlib import Path
from typing import Any


_RULES_PATH = Path(__file__).with_name("conversation_rules.json")
_CONVERSATION_RULES = json.loads(_RULES_PATH.read_text(encoding="utf-8"))
_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "can", "could", "do", "does",
    "for", "from", "how", "i", "in", "is", "it", "me", "of", "on", "or", "the",
    "this", "that", "to", "was", "what", "when", "where", "which", "who", "why", "must",
    "with", "would", "you", "your", "about", "tell", "please", "find", "show",
    "až", "aby", "ani", "co", "jak", "jako", "je", "jsou", "který", "která",
    "kdo", "kdy", "kde", "kolik", "má", "může", "na", "nebo", "od", "o", "pro",
    "se", "si", "to", "ten", "ta", "tě", "v", "ve", "z", "za", "že", "mi",
    "mě", "prosím", "najdi", "ukaž", "řekni", "více", "jaký", "jaká",
}
_NEGATION = re.compile(
    r"\b(?:not|never|no|cannot|mustn't|isn't|aren't|doesn't|don't|ne|nikdy|není|nejsou|nemusí|nelze|nemůže)\b",
    re.IGNORECASE,
)
_QUESTION_PATTERNS = [
    ("comparison", r"\b(?:difference between|compare|versus|vs\.?|rozdíl mezi|porovnej)\b"),
    ("time", r"\b(?:when|how long|what date|deadline|duration|kdy|jak dlouho|termín|doba)\b"),
    ("quantity", r"\b(?:how many|how much|number of|kolik|počet)\b"),
    ("location", r"\b(?:where|location|find|kde|umístění|najdu)\b"),
    ("responsibility", r"\b(?:who|responsible|owner|role|kdo|odpovídá|zodpovědnost)\b"),
    ("procedure", r"\b(?:how do i|how can i|how to|steps to|postup|jak mám|jak mohu)\b"),
    ("requirement", r"\b(?:required|requirement|must|need to|necessary|požad|musí|nutné|potřeb)\b"),
    ("definition", r"\b(?:what is|what are|define|meaning of|co je|co jsou|význam)\b"),
    ("description", r"\b(?:how does|how do|describe|explain|jak funguje|popiš|vysvětli)\b"),
    ("boolean", r"^(?:is|are|does|do|can|must|has|have|je|jsou|má|může|musí)\b"),
]
_FOLLOW_UP = re.compile(
    r"\b(?:it|that|this|them|they|there|its|one|to|toho|tom|ní|nich|tam|ono)\b",
    re.IGNORECASE,
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_TOKEN = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)
_ANSWER_HINTS = {
    "responsibility": {"responsible", "responsibility", "manager", "leader", "owner", "role", "odpovídá", "vedoucí"},
    "time": {"day", "days", "week", "weeks", "month", "months", "year", "years", "deadline", "termín", "dní", "týdnů"},
    "quantity": {"number", "total", "count", "počet", "celkem"},
    "requirement": {"required", "must", "need", "necessary", "musí", "nutné", "požadavek"},
    "definition": {"means", "defined", "refers", "je", "znamená", "označuje"},
}


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _tokens(text: str) -> list[str]:
    return [token for token in _TOKEN.findall(_normalize(text)) if token not in _STOP_WORDS]


def _classify(question: str) -> str:
    normalized = _normalize(question)
    for question_type, pattern in _QUESTION_PATTERNS:
        if re.search(pattern, normalized):
            return question_type
    return "general"


def _match_rule(question: str) -> tuple[dict[str, Any], re.Match[str]] | None:
    for rule in sorted(_CONVERSATION_RULES, key=lambda item: item["priority"], reverse=True):
        match = re.fullmatch(rule["pattern"], question.strip(), flags=re.IGNORECASE)
        if match:
            return rule, match
    return None


def _bm25(query_terms: list[str], passages: list[dict[str, Any]]) -> list[tuple[float, dict[str, Any]]]:
    if not query_terms or not passages:
        return []
    documents = [
        _tokens(f"{passage.get('section', '')} {passage['text']}")
        for passage in passages
    ]
    average_length = sum(map(len, documents)) / len(documents) or 1
    document_frequency = {
        term: sum(term in set(document) for document in documents)
        for term in set(query_terms)
    }
    ranked = []
    for passage, terms in zip(passages, documents):
        term_counts = {term: terms.count(term) for term in set(query_terms)}
        score = 0.0
        for term in set(query_terms):
            frequency = term_counts[term]
            if not frequency:
                continue
            inverse_frequency = math.log(
                1 + (len(passages) - document_frequency[term] + 0.5)
                / (document_frequency[term] + 0.5)
            )
            denominator = frequency + 1.5 * (1 - 0.75 + 0.75 * len(terms) / average_length)
            score += inverse_frequency * frequency * 2.5 / denominator
            if term in _tokens(passage.get("section", "")):
                score += 0.35
        phrase = " ".join(query_terms)
        if phrase and phrase in _normalize(passage["text"]):
            score += 1.0
        if score:
            ranked.append((score, passage))
    return sorted(ranked, key=lambda result: result[0], reverse=True)


def _source(
    passage: dict[str, Any],
    document: dict[str, Any],
    all_passages: list[dict[str, Any]],
) -> dict[str, Any]:
    neighbors = [
        item["text"]
        for item in all_passages
        if item["document_id"] == passage["document_id"]
        and abs(item["position"] - passage["position"]) == 1
    ]
    return {
        "title": document["title"],
        "path": document["path"],
        "section": passage.get("section") or "",
        "page": passage.get("page"),
        "passage_id": passage["id"],
        "excerpt": passage["text"],
        "context": "\n".join(neighbors),
    }


def _response(
    status: str,
    answer: str,
    state: dict[str, Any],
    debug: dict[str, Any] | None = None,
    sources: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "answer": answer,
        "sources": sources or [],
        "debug": debug or {},
        "state": state,
    }


def _local(language: str, english: str, czech: str) -> str:
    return czech if language == "cs" else english


def _rule_answer(rule: dict[str, Any], language: str, name: str, turn: int) -> str:
    response = rule["responses"].get(language, rule["responses"]["en"])
    if isinstance(response, list):
        response = response[turn % len(response)]
    return response.format(
        name=name,
        name_suffix=f", {name}" if name else "",
    )


class DocumentChat:
    """A small stateless engine; callers own and persist each conversation state."""

    def create_session(self) -> dict[str, Any]:
        return {"id": uuid.uuid4().hex, "topic": "", "last_question": "", "last_sources": []}

    def reset_session(self) -> dict[str, Any]:
        return self.create_session()

    def get_index_status(self, index: dict[str, Any]) -> dict[str, Any]:
        return {
            "document_count": len(index.get("documents", [])),
            "passage_count": len(index.get("passages", [])),
            "indexed_at": index.get("indexed_at"),
            "warnings": index.get("warnings", []),
            "documents": index.get("documents", []),
        }

    def ask(
        self,
        question: str,
        index: dict[str, Any],
        state: dict[str, Any] | None = None,
        language: str = "en",
        user_name: str | None = None,
    ) -> dict[str, Any]:
        conversation = dict(state or self.create_session())
        conversation.setdefault("preferred_name", user_name or "")
        conversation.setdefault("turn_count", 0)
        text = question.strip()
        if not text:
            return _response(
                "CLARIFICATION_REQUIRED",
                _local(language, "Please enter a question.", "Zadejte prosím otázku."),
                conversation,
            )

        matched_rule = _match_rule(text)
        rule, match = matched_rule if matched_rule else (None, None)
        if rule and rule["intent"] == "remember_name" and match:
            name = match.group("name").strip(" '’-.")
            conversation["preferred_name"] = name[:1].upper() + name[1:]
            response = _rule_answer(
                rule,
                language,
                conversation["preferred_name"],
                conversation["turn_count"],
            )
            conversation["turn_count"] += 1
            return _response("CONVERSATION", response, conversation)
        if rule and rule["intent"] == "forget_name":
            conversation["preferred_name"] = ""
            response = _rule_answer(rule, language, "", conversation["turn_count"])
            conversation["turn_count"] += 1
            return _response("CONVERSATION", response, conversation)
        if rule and rule["intent"] == "name_query":
            name = conversation.get("preferred_name") or user_name or ""
            response = (
                _rule_answer(rule, language, name, conversation["turn_count"])
                if name
                else rule["unknown_responses"].get(language, rule["unknown_responses"]["en"])
            )
            conversation["turn_count"] += 1
            return _response("CONVERSATION", response, conversation)
        if rule and rule["intent"] in {
            "greeting",
            "thanks",
            "wellbeing",
            "support",
            "celebration",
        }:
            name = conversation.get("preferred_name") or user_name or ""
            response = _rule_answer(rule, language, name, conversation["turn_count"])
            conversation["turn_count"] += 1
            return _response(
                "CONVERSATION",
                response,
                conversation,
            )
        if rule and rule["intent"] == "source_request":
            sources = conversation.get("last_sources", [])
            answer = (
                rule["responses"].get(language, rule["responses"]["en"])
                if sources
                else _local(
                    language,
                    "I don’t have a source to show yet. Ask me about a topic in the indexed documents first.",
                    "Zatím nemám zdroj, který bych mohla ukázat. Nejprve se zeptejte na téma ze zaindexovaných dokumentů.",
                )
            )
            return _response("ANSWER_FOUND" if sources else "NO_ANSWER", answer, conversation, sources=sources)

        expanded_question = text
        more_request = bool(rule and rule["intent"] == "more")
        if rule and rule["intent"] == "more":
            if not conversation.get("last_question"):
                return _response(
                    "CLARIFICATION_REQUIRED",
                    _local(language, "What topic would you like to explore?", "Jakému tématu se chcete věnovat?"),
                    conversation,
                )
            expanded_question = conversation["last_question"]
        elif conversation.get("topic") and _FOLLOW_UP.search(text):
            expanded_question = f"{text} {conversation['topic']}"

        query_terms = _tokens(expanded_question)
        question_type = _classify(text)
        if not query_terms:
            return _response(
                "CLARIFICATION_REQUIRED",
                _local(
                    language,
                    "Could you add a little more about what you’re trying to find? I’ll help you narrow it down.",
                    "Můžete doplnit, co se snažíte najít? Pomohu vám dotaz upřesnit.",
                ),
                conversation,
                {"question_type": question_type, "keywords": []},
            )

        passages = index.get("passages", [])
        ranked = _bm25(query_terms, passages)
        if more_request:
            previous = {
                source.get("passage_id")
                for source in conversation.get("last_sources", [])
            }
            alternatives = [
                candidate
                for candidate in ranked
                if candidate[1].get("id") not in previous
            ]
            if alternatives:
                ranked = alternatives
        if not ranked:
            conversation["last_question"] = text
            conversation["last_answer"] = _local(
                language,
                "I couldn’t find a close match in the indexed documents yet. Try a different phrase, or tell me a little more about what you need.",
                "V zaindexovaných dokumentech jsem zatím nenašla blízkou shodu. Zkuste jinou formulaci nebo mi řekněte trochu víc o tom, co potřebujete.",
            )
            conversation["last_sources"] = []
            return _response(
                "NO_ANSWER",
                conversation["last_answer"],
                conversation,
                {"question_type": question_type, "keywords": query_terms, "expanded_query": expanded_question, "reason": "No matching terms."},
            )

        documents = {document["id"]: document for document in index.get("documents", [])}
        selected = ranked[:3]
        if question_type in {"boolean", "requirement"} and len(selected) > 1:
            first_coverage = len(set(query_terms) & set(_tokens(selected[0][1]["text"]))) / len(set(query_terms))
            second_coverage = len(set(query_terms) & set(_tokens(selected[1][1]["text"]))) / len(set(query_terms))
            first_negative = bool(_NEGATION.search(selected[0][1]["text"]))
            second_negative = bool(_NEGATION.search(selected[1][1]["text"]))
            if first_coverage >= 0.5 and second_coverage >= 0.5 and first_negative != second_negative:
                sources = [
                    _source(passage, documents[passage["document_id"]], passages)
                    for _, passage in selected[:2]
                    if passage["document_id"] in documents
                ]
                answer = _local(
                    language,
                    "The indexed passages may conflict. Please compare the cited wording and its context.",
                    "Zaindexované pasáže si mohou odporovat. Porovnejte prosím citované znění a jeho souvislosti.",
                )
                conversation.update(
                    {"topic": conversation.get("topic") or " ".join(query_terms), "last_question": text, "last_answer": answer, "last_sources": sources}
                )
                return _response(
                    "CONFLICTING_INFORMATION",
                    answer,
                    conversation,
                    {"question_type": question_type, "keywords": query_terms, "expanded_query": expanded_question},
                    sources,
                )

        best_score, best_passage = selected[0]
        best_tokens = set(_tokens(best_passage["text"]))
        coverage = len(set(query_terms) & best_tokens) / max(1, len(set(query_terms)))
        if coverage < 0.2:
            conversation["last_question"] = text
            conversation["last_sources"] = []
            return _response(
                "NO_ANSWER",
                _local(
                    language,
                    "I couldn’t find enough evidence to answer that from the indexed documents yet. A different phrase may help.",
                    "V zaindexovaných dokumentech jsem zatím nenašla dost podkladů pro odpověď. Může pomoci jiná formulace.",
                ),
                conversation,
                {
                    "question_type": question_type,
                    "keywords": query_terms,
                    "expanded_query": expanded_question,
                    "reason": "The best passage has too little question-term coverage.",
                },
            )

        if question_type == "procedure":
            answer = best_passage["text"]
        else:
            sentences = [
                sentence.strip()
                for sentence in _SENTENCE_SPLIT.split(best_passage["text"])
                if sentence.strip()
            ]
            answer_hints = _ANSWER_HINTS.get(question_type, set())
            answer = max(
                sentences,
                key=lambda sentence: (
                    len(set(query_terms) & set(_tokens(sentence)))
                    + 2 * len(answer_hints & set(_tokens(sentence)))
                ),
                default=best_passage["text"],
            )
        sources = [
            _source(passage, documents[passage["document_id"]], passages)
            for _, passage in selected
            if passage["document_id"] in documents
        ]
        if coverage < 0.4:
            status = "RELEVANT_PASSAGES"
            answer = _local(
                language,
                "I found a related passage, but it does not directly answer the question. Please check the cited excerpt.",
                "Našel jsem související pasáž, ale neodpovídá přímo na otázku. Prohlédněte si prosím citovaný úryvek.",
            )
        elif coverage < 0.65:
            status = "PARTIAL_ANSWER"
            answer = _local(
                language,
                f"I found a relevant passage, but it may not answer every part of your question: {answer}",
                f"Našel jsem související pasáž, která ale nemusí odpovídat na celou otázku: {answer}",
            )
        else:
            status = "ANSWER_FOUND"

        topic = conversation.get("topic") or " ".join(
            term for term in _tokens(text) if term not in {"responsible", "required"}
        )
        conversation.update(
            {
                "topic": topic,
                "last_question": text,
                "last_answer": answer,
                "last_sources": sources,
            }
        )
        debug = {
            "question_type": question_type,
            "keywords": query_terms,
            "expanded_query": expanded_question,
            "ranking_score": round(best_score, 4),
            "coverage": round(coverage, 3),
            "candidates": [
                {
                    "path": documents.get(passage["document_id"], {}).get("path", ""),
                    "passage_id": passage.get("id"),
                    "score": round(score, 4),
                }
                for score, passage in selected
            ],
        }
        return _response(status, answer, conversation, debug, sources)
