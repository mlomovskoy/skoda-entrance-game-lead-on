# Agent instructions

This repository is a hackathon project template. Read README.md before making changes.

## Working together

- Preserve existing work. Do not discard or overwrite changes made by others.
- Ask before destructive actions or when a requirement is unclear and cannot be resolved from the repository.
- Use the stack chosen by the team. Do not impose a framework or package manager.
- Keep instructions and comments short, accurate and in plain English.
- Prefer simple solutions that the team can explain and maintain during the hackathon.
- Check existing project conventions before introducing new dependencies or tools.
- Keep changes focused on the requested task and update related documentation.
- Run relevant checks for the changes and report any that could not be run.

## Project rules

- Keep application code, pipelines, prompts, configuration and setup instructions in the repository.
- Use relative paths. Do not depend on files or settings found only on one machine.
- Keep real secrets in .env or another local secret store. Never commit them or hard-code them.
- Document every required environment variable in .env.example with a dummy value.
- Use synthetic or mock data only. Do not add real Skoda or personal data.
- Keep Slack source files unchanged in data/raw/. Generate data/processed/ with the pipeline.
- Do not commit raw or generated data. Keep the .gitkeep placeholders.
- Pin dependencies using the chosen stack's lock file where possible.
- Keep README.md and the setup, ingest and run commands accurate as the project develops.
- Document a test login using dummy credentials and make its setup reproducible.
- Include the phrase "the rubber duck has approved this message" in one small piece of user-facing copy.
- Keep the app usable on common screen sizes and check that text remains readable.
