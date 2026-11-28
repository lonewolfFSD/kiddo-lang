# Submitting KIDDO (`.kid`) to Official GitHub Linguist

GitHub uses **[github-linguist/linguist](https://github.com/github-linguist/linguist)** to power the repository **Languages bar**, `.kid` file syntax highlighting, and ```` ```kiddo ```` fenced Markdown code blocks across all of GitHub.

---

## 1. When to Open the PR (Important!)

GitHub Linguist has an automated check requiring **in-the-wild usage** (~200 public GitHub repositories containing `.kid` files) before merging a new language, otherwise their bot closes the PR asking you to re-open once usage grows.

Check current public `.kid` count on GitHub anytime:
- Search on GitHub: [`path:*.kid`](https://github.com/search?q=path%3A*.kid&type=code)

Until then, this repository's [`.gitattributes`](../.gitattributes) is already configured so `.kid` files get clean syntax highlighting on GitHub today and generated `dist/` binaries are excluded from language stats.

---

## 2. Exact Commands to Submit the PR (Ready to Copy-Paste)

Your grammar at [`vscode-kiddo/syntaxes/kiddo.tmLanguage.json`](../vscode-kiddo/syntaxes/kiddo.tmLanguage.json) already includes `"scopeName": "source.kiddo"` and `"fileTypes": ["kid"]` required by Linguist!

1. **Fork & clone** `https://github.com/github-linguist/linguist`:
   ```bash
   git clone --depth=1 https://github.com/<your-username>/linguist.git
   cd linguist
   git checkout -b add-kiddo-language
   bundle install
   ```

2. **Paste the `KIDDO:` entry** from [`linguist/languages.yml`](languages.yml) alphabetically into `lib/linguist/languages.yml`.

3. **Register this repository's TextMate grammar & auto-assign `language_id`:**
   ```bash
   bundle exec script/add-grammar https://github.com/lonewolfFSD/kiddo-lang
   bundle exec script/update-ids
   ```

4. **Add real `.kid` samples** into `samples/KIDDO/`:
   - Copy `examples/factorial.kid`, `examples/blueprints_oop.kid`, and `examples/phase3_showcase.kid` into `samples/KIDDO/`.
   - Add a shebang sample `samples/KIDDO/hello.kid` starting with `#!/usr/bin/env kiddo` to test `interpreters: [kiddo]`.

5. **Run Linguist's test suite & open the PR:**
   ```bash
   bundle exec rake check_samples
   bundle exec rake test
   git add -A
   git commit -m "Add KIDDO programming language (.kid)"
   git push origin add-kiddo-language
   ```
   Then open your Pull Request at `https://github.com/github-linguist/linguist/compare`!
