# 문서 작성 및 번역 가이드

이 문서는 프로젝트 문서를 작성·수정하거나, 새 언어 번역을 추가하려는 기여자를 위한 가이드입니다.

---

## 문서 구조

### 폴더 레이아웃

```
docs/
├── index.ko.md              # 홈 (한국어)
├── index.en.md              # 홈 (영어)
├── getting-started/
│   ├── installation.ko.md
│   ├── installation.en.md
│   └── ...
├── api/
├── guides/
├── deployment/
└── development/
```

### 파일 명명 규칙

| 로케일 | 접미사 | 예시 |
|--------|--------|------|
| 한국어 (기본) | `.ko.md` | `installation.ko.md` |
| 영어 | `.en.md` | `installation.en.md` |
| 일본어 (추가 시) | `.ja.md` | `installation.ja.md` |

- **기본 언어는 한국어(`ko`)**입니다.
- 영어(`.en.md`)가 없으면 해당 페이지는 한국어 문서가 영어 경로에서도 표시됩니다 (`fallback_to_default: true`).

### 번역 기준

!!! important "기준 언어"
    **번역에 문제가 있을 경우 한국어 자료를 메인(기준)으로 삼습니다.**  
    In case of discrepancies in translation, the **Korean version is the authoritative source.**

---

## 새 문서 작성하기

### 1. 파일 생성

적절한 폴더에 `파일명.ko.md`를 만듭니다.

```markdown
# 페이지 제목

본문 내용...
```

### 2. nav에 추가

`mkdocs.yml`의 `nav` 섹션에 항목을 추가합니다.  
**로케일 접미사 없이** 파일명만 씁니다 (i18n 플러그인이 자동 매핑).

```yaml
nav:
  - Development:
    - Rate Limiting: development/rate-limit.md      # .ko.md / .en.md 자동 매핑
    - Testing: development/testing.md
    - 새 문서: development/new-doc.md               # 추가
```

### 3. 영어 버전 (선택)

영어 문서를 제공하려면 같은 경로에 `.en.md` 파일을 만듭니다.

```
docs/development/new-doc.ko.md   ← 한국어
docs/development/new-doc.en.md   ← 영어 (선택)
```

영어 파일이 없으면 `/en/...` 경로에서도 한국어 문서가 보입니다.

---

## 마크다운 기능

이 프로젝트는 MkDocs Material 테마와 여러 확장을 사용합니다.

### 코드 블록

````markdown
```python
def hello():
    print("Hello, World!")
```
````

- 줄 번호 자동 (`anchor_linenums`)
- 복사 버튼 (`content.code.copy`)

### Admonition (콜아웃)

```markdown
!!! note "참고"
    중요한 정보를 강조할 때 사용합니다.

!!! warning "주의"
    주의가 필요한 내용입니다.

!!! tip "팁"
    유용한 팁입니다.
```

**결과:**

!!! note "참고"
    중요한 정보를 강조할 때 사용합니다.

### 접을 수 있는 블록

```markdown
??? info "클릭해서 펼치기"
    숨겨진 내용입니다.
```

### 탭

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

### Mermaid 다이어그램

````markdown
```mermaid
flowchart LR
    A[시작] --> B[처리]
    B --> C[끝]
```
````

### 표

```markdown
| 열1 | 열2 | 열3 |
|-----|-----|-----|
| 값1 | 값2 | 값3 |
```

---

## 새 언어 추가하기

프로젝트에 새 언어(예: 일본어)를 추가하려면:

### 1. mkdocs.yml 수정

`plugins` → `i18n` → `languages`에 새 로케일을 추가합니다.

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
        - locale: ja              # 추가
          name: 日本語
          build: true
```

### 2. 번역 파일 생성

번역할 페이지마다 `.ja.md` 파일을 만듭니다.

```
docs/index.ja.md
docs/getting-started/installation.ja.md
...
```

### 3. Fallback 동작

- 일본어 파일이 없는 페이지는 **기본 언어(ko) 문서**가 `/ja/...` 경로에서 표시됩니다.
- 전체 번역이 완료되지 않아도 사이트는 정상 빌드됩니다.

### 4. 테마 언어 (선택)

MkDocs Material 테마 UI도 해당 언어로 보이게 하려면, 테마가 그 언어를 지원하는지 확인하세요.  
지원 언어 목록: [MkDocs Material Localization](https://squidfunk.github.io/mkdocs-material/setup/changing-the-language/)

---

## 로컬에서 문서 확인

문서 빌드 도구는 `requirements-docs.txt`에 버전이 고정되어 있습니다. `requirements-dev.txt`로 만든 개발 환경에는 이미 들어 있습니다.

```bash
# 의존성 설치 (최초 1회)
pip install -r requirements-docs.txt

# docs/api/openapi.json을 만들고 개발 서버 실행 (Windows는 .\scripts\serve-docs.ps1)
./scripts/serve-docs.sh

# 브라우저에서 확인
# http://127.0.0.1:8000
```

CI(`.github/workflows/docs.yml`)는 문서에 닿는 PR마다 `mkdocs build --strict`로 빌드하고, `main`에 병합되면 그 빌드 결과를 <https://onprem-hipster-timer.github.io/backend/>에 배포합니다. `--strict`는 경고가 하나라도 있으면 빌드를 실패시킵니다. PR을 올리기 전에 같은 명령으로 빌드합니다. REST API 페이지의 Swagger UI가 읽는 `docs/api/openapi.json`이 없어도 경고가 나므로, 위 스크립트를 한 번 실행한 뒤에 빌드합니다.

```bash
mkdocs build --strict
```

### 언어별 확인

- 한국어: `http://127.0.0.1:8000/`
- 영어: `http://127.0.0.1:8000/en/`

### Material for MkDocs 지원 종료 경고

`mkdocs serve`와 `mkdocs build`는 Material for MkDocs의 지원이 2027년 5월 5일에 끝나니 후속 도구인 [Zensical](https://zensical.org/)을 써 보라는 경고를 출력합니다. 이 경고는 빌드 결과에 영향을 주지 않고 `--strict` 빌드도 실패시키지 않습니다.

이 문서 사이트는 아직 Material for MkDocs로 빌드합니다. Zensical은 [MkDocs 플러그인 호환 표](https://zensical.org/docs/compatibility/mkdocs/plugins/)에 없는 플러그인의 설정을 무시하는데, 이 사이트가 쓰는 아래 두 플러그인이 그 표에 없습니다.

- `i18n`(mkdocs-static-i18n)은 한국어 페이지를 `/`에, 영어 페이지를 `/en/`에 만듭니다. Zensical로 빌드하면 언어별 주소가 만들어지지 않습니다.
- `swagger-ui-tag`(mkdocs-swagger-ui-tag)는 [REST API](../api/rest-api.ko.md) 페이지에 Swagger UI를 넣습니다. Zensical로 빌드하면 이 페이지에 Swagger UI가 나오지 않습니다.

두 기능은 Zensical 백로그의 [mkdocs-static-i18n 지원](https://github.com/zensical/backlog/issues/1)과 [OpenAPI 문서](https://github.com/zensical/backlog/issues/62) 항목입니다. Zensical이 두 기능을 지원하면 문서 빌드를 Zensical로 옮기고, 그때 이 경고도 사라집니다.

---

## 스타일 가이드

### 제목

- H1(`#`)은 페이지당 1개만 사용 (페이지 제목)
- H2(`##`) 이하로 섹션 구분

### 링크

문서끼리의 링크는 언어 접미사 없이 씁니다.

```markdown
자세한 내용은 [인증 가이드](../guides/auth.md)를 참고하세요.
```

빌드는 이 링크를 같은 언어의 문서로 잇고, 그 언어의 문서가 없으면 한국어 문서로 잇습니다. 한국어 문서만 있는 페이지는 영어 사이트(`/en/`)에도 실리는데, 영어 사이트에는 영어 문서가 있는 페이지의 `.ko.md`가 없어서 `.ko.md`로 쓴 링크가 대상을 찾지 못합니다.

번역이 있는 문서의 절로 링크하려면 그 제목에 두 언어가 함께 쓰는 ID를 붙이고 그 ID로 링크합니다. 자동으로 만드는 ID는 제목 글자를 따르므로 언어마다 다릅니다.

```markdown
## 프록시 설정 (Cloudflare / 신뢰할 수 있는 프록시) { #proxy-settings }
```

```markdown
[프록시 설정](../getting-started/configuration.md#proxy-settings)
```

사이트에 그대로 싣는 저장소 루트 파일(README, CONTRIBUTING 등)은 GitHub에서도 읽으므로 실제 파일 이름으로 링크합니다. 그중 `docs/` 밖의 파일로 거는 링크는 사이트에 대상이 없으니 GitHub 주소로 씁니다.

```markdown
[SECURITY.md](https://github.com/onprem-hipster-timer/backend/blob/main/SECURITY.md)
```

**외부 링크**:

```markdown
[MkDocs 공식 문서](https://www.mkdocs.org/)
```

### 이미지

```markdown
![대체 텍스트](../assets/image.png)
```

이미지는 `docs/assets/` 폴더에 저장합니다.

### 용어 일관성

| 영어 | 한국어 |
|------|--------|
| Schedule | 일정 |
| Timer | 타이머 |
| Todo | 투두 |
| Tag | 태그 |
| Authentication | 인증 |
| Rate Limiting | Rate Limiting (그대로) |

---

## 기여 절차

1. 저장소 Fork 또는 브랜치 생성
2. 문서 작성/수정
3. 로컬에서 확인하고 `mkdocs build --strict`로 빌드
4. Pull Request 생성
5. 리뷰 후 병합

문서 기여를 환영합니다!
