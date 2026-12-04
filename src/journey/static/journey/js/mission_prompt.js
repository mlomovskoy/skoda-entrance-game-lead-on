document.querySelectorAll("form[data-completion-question]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    const answer = window.prompt(form.dataset.completionQuestion);
    if (answer === null || !answer.trim()) {
      event.preventDefault();
      return;
    }

    const answerField = form.querySelector('input[name="reflection_answer"]');
    answerField.value = answer.trim();
  });
});
