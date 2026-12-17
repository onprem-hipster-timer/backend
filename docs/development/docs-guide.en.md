# Documentation & Translation Guide

This guide is for contributors who want to write, edit, or translate project documentation.

---

## Documentation Structure

### Folder Layout

```
docs/
├── index.ko.md              # Home (Korean)
├── index.en.md              # Home (English)
├── getting-started/
│   ├── installation.ko.md
│   ├── installation.en.md
│   └── ...
├── api/
├── guides/
├── deployment/
└── development/
```

### File Naming Convention

| Locale | Suffix | Example |
|--------|--------|---------|
| Korean (default) | `.ko.md` | `installation.ko.md` |
| English | `.en.md` | `installation.en.md` |
| Japanese (if added) | `.ja.md` | `installation.ja.md` |

- **The default language is Korean (`ko`)**.
- If an English file (`.en.md`) doesn't exist, the Korean document will be displayed at the English path (`fallback_to_default: true`).

### Authoritative Language

!!! important "Authoritative source"
    **In case of discrepancies in translation, the Korean version is the authoritative source.**

---

## Writing New Documentation

### 1. Create the File

Create `filename.ko.md` in the appropriate folder.

```markdown
# Page Title

Content goes here...
```

### 2. Add to nav

Add an entry to the `nav` section in `mkdocs.yml`.  
**Use the filename without the locale suffix** (the i18n plugin maps automatically).

```yaml
nav:
  - Development:
    - Rate Limiting: development/rate-limit.md      # .ko.md / .en.md auto-mapped
    - Testing: development/testing.md
    - New Doc: development/new-doc.md               # Add here
```

### 3. English Version (Optional)

To provide an English version, create a `.en.md` file at the same path.

```
docs/development/new-doc.ko.md   ← Korean
docs/development/new-doc.en.md   ← English (optional)
```

If no English file exists, the Korean document will be shown at `/en/...` paths.

---

## Markdown Features

This project uses MkDocs Material theme with several extensions.

### Code Blocks

````markdown
```python
def hello():
    print("Hello, World!")
```
````

- Automatic line numbers (`anchor_linenums`)
- Copy button (`content.code.copy`)

### Admonitions (Callouts)

```markdown
!!! note "Note"
    Use this to highlight important information.

!!! warning "Warning"
    Content that requires caution.

!!! tip "Tip"
    A useful tip.
```

**Result:**

!!! note "Note"
    Use this to highlight important information.

### Collapsible Blocks

```markdown
??? info "Click to expand"
    Hidden content here.
```

### Tabs

```markdown
=== "Python"
    ```python
    print("Hello")
    ```

=== "JavaScript"
    ```javascript
    console.log("Hello");
    ```
```

### Mermaid Diagrams

````markdown
```mermaid
flowchart LR
    A[Start] --> B[Process]
    B --> C[End]
```
````

### Tables

```markdown
| Column1 | Column2 | Column3 |
|---------|---------|---------|
| Value1  | Value2  | Value3  |
```

---

## Adding a New Language

To add a new language (e.g., Japanese) to the project:

### 1. Edit mkdocs.yml

Add the new locale under `plugins` → `i18n` → `languages`.

```yaml
plugins:
  - i18n:
      docs_structure: suffix
      fallback_to_default: true
      languages:
        - locale: ko
          name: 한국어
          default: true
          build: true
        - locale: en
          name: English
          build: true
        - locale: ja              # Add this
          name: 日本語
          build: true
```

### 2. Create Translation Files

Create `.ja.md` files for each page you want to translate.

```
docs/index.ja.md
docs/getting-started/installation.ja.md
...
```

### 3. Fallback Behavior

- Pages without a Japanese file will display the **default language (ko) document** at `/ja/...` paths.
- The site builds normally even if translation is incomplete.

### 4. Theme Language (Optional)

To display MkDocs Material theme UI in the target language, verify the theme supports it.  
Supported languages: [MkDocs Material Localization](https://squidfunk.github.io/mkdocs-material/setup/changing-the-language/)

---

## Previewing Locally

The docs build tools are pinned in `requirements-docs.txt`. A development environment set up from `requirements-dev.txt` already has them.

```bash
# Install dependencies (first time only)
pip install -r requirements-docs.txt

# Generate docs/api/openapi.json and run the development server (on Windows, .\scripts\serve-docs.ps1)
./scripts/serve-docs.sh

# View in browser
# http://127.0.0.1:8000
```

CI (`.github/workflows/docs.yml`) builds with `mkdocs build --strict` on every PR that touches the docs, and deploys the build to <https://onprem-hipster-timer.github.io/backend/> once it is merged into `main`. `--strict` fails the build on any warning. Build with the same command before opening a PR. A missing `docs/api/openapi.json`, which the Swagger UI on the REST API page reads, is also a warning, so run the script above once before building.

```bash
mkdocs build --strict
```

### Language-specific URLs

- Korean: `http://127.0.0.1:8000/`
- English: `http://127.0.0.1:8000/en/`

### Material for MkDocs End-of-Life Warning

`mkdocs serve` and `mkdocs build` print a warning that Material for MkDocs reaches end of life on May 5, 2027 and suggest trying its successor, [Zensical](https://zensical.org/). The warning does not affect the build output and does not fail a `--strict` build.

This site is still built with Material for MkDocs. Zensical ignores the configuration of plugins that are not in its [MkDocs plugin compatibility list](https://zensical.org/docs/compatibility/mkdocs/plugins/), and two plugins this site uses are not in that list.

- `i18n` (mkdocs-static-i18n) builds the Korean pages under `/` and the English pages under `/en/`. A Zensical build does not create these per-language URLs.
- `swagger-ui-tag` (mkdocs-swagger-ui-tag) embeds Swagger UI in the [REST API](../api/rest-api.en.md) page. A Zensical build leaves that page without Swagger UI.

Both are items in the Zensical backlog: [mkdocs-static-i18n support](https://github.com/zensical/backlog/issues/1) and [OpenAPI documentation](https://github.com/zensical/backlog/issues/62). Once Zensical supports both, the docs build moves to Zensical and the warning goes away.

---

## Style Guide

### Headings

- Use only one H1 (`#`) per page (page title)
- Use H2 (`##`) and below for sections

### Links

Write links between pages without the language suffix.

```markdown
See the [Authentication Guide](../guides/auth.md) for details.
```

The build points such a link to the page in the same language, or to the Korean page when that language has none. Pages that exist only in Korean are also published on the English site (`/en/`), and the English site has no `.ko.md` of a page that has an English version, so a link written with `.ko.md` cannot find its target there.

To link to a section of a page that has a translation, give its heading an ID that both languages share and link to that ID. Generated IDs follow the heading text, so they differ between languages.

```markdown
## Proxy Settings (Cloudflare / Trusted Proxy) { #proxy-settings }
```

```markdown
[Proxy Settings](../getting-started/configuration.md#proxy-settings)
```

Repository root files that the site includes as they are (README, CONTRIBUTING and others) are also read on GitHub, so they link with real file names. Links from them to files outside `docs/` have no target on the site, so write those as GitHub URLs.

```markdown
[SECURITY.md](https://github.com/onprem-hipster-timer/backend/blob/main/SECURITY.md)
```

**External links**:

```markdown
[MkDocs Official Docs](https://www.mkdocs.org/)
```

### Images

```markdown
![Alt text](../assets/image.png)
```

Store images in the `docs/assets/` folder.

### Terminology Consistency

| English | Korean |
|---------|--------|
| Schedule | 일정 |
| Timer | 타이머 |
| Todo | 투두 |
| Tag | 태그 |
| Authentication | 인증 |
| Rate Limiting | Rate Limiting |

---

## Contribution Process

1. Fork the repository or create a branch
2. Write/edit documentation
3. Preview locally and build with `mkdocs build --strict`
4. Create a Pull Request
5. Merge after review

Documentation contributions are welcome!
