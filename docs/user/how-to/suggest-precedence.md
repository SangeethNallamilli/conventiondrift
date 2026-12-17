# Suggest precedence

Code and documentation can disagree. A one-sentence instruction in an agent instruction file tells coding agents which side to follow and to report inconsistencies.

## Print the suggestion

```sh
conventiondrift suggest-precedence
```

It prints one sentence, its source, and example instruction files where you can put it:

> When a repository's documentation and its existing code disagree, follow the conventions used in the existing code, and in your final reply point out each inconsistency you found between the documentation and the code.
>
> Source: Xu & Wu, arXiv:2610.30571.
>
> Put it in an instruction file the coding agent reads, for example:
>   AGENTS.md
>   CLAUDE.md
>   .github/copilot-instructions.md

## Properties

- The command reads no repository and takes no options. Extra arguments are a usage error (exit 2).
- It writes no file in the repository or in your home directory and always exits 0.
- It prints plain text with no color codes.
- Copy the sentence into an instruction file yourself, or ask the coding agent to add it. conventiondrift never edits your files.
