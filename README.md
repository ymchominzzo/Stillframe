# stillframe

이미지 명세 엔진. 생성 **전에** 이미지 명세(프롬프트 구조·오브제 기하·광원·팔레트·의도 선언)를 선언 판정한다. Choreo 방식: 선언된 값에 대한 결정론 계산만 하며, 생성 모델 없이 돈다.

## 역할 분리

| 이름 | 역할 | 이 레포 |
|---|---|---|
| **stillframe** | 명세 엔진 본체. DSL 파서 + 선언 판정 (`engine.py`) | 있음 |
| **canvaslint** | 선언 lint 규칙 자체. `evaluate()`의 `lint[]` 출력이 그 결과 | 있음 (엔진 내장) |
| **framecheck** | 생성 **후** 픽셀 검수 (팔레트 히스토그램, 보호 마스크 동일성, OCR 대조 등 측정층) | 없음. 별도 층 |

선언 판정과 픽셀 측정은 다른 층이다. stillframe은 결과 이미지를 보지 않는다.

## 실행

```sh
python3 test_stillframe.py   # 테스트 (외부 의존성 없음)
```

```python
from engine import canonical_palette, check, evaluate

check(dsl)     # 문법/의미 검사만. {ok, errors: [{line, text, reason}], unsupported}
evaluate(dsl)  # 선언 판정. verdict/1 공통 필드 + {palette, unsupported, summary}
canonical_palette(dsl)  # [{name, hex?, share, colorspace}]
```

`passed`는 error 심각도 lint 실패가 없을 때만 참이다. warning은 막지 않는다. 판정 못 한 줄은 `unsupported`에 수집되고, 있으면 통과하지 못한다.

## 문법

줄 단위 DSL. 빈 줄과 `#` 주석은 무시한다.

```
frame(width=1024, height=1024)
field subject: "a single cat" count=1 kind=living motion=static
field action: "sitting and looking at the camera" motion=static
field setting: "a quiet studio with a plain backdrop"
field style: "soft photographic portrait"
field lighting: "warm key light from the left, gentle fill, rim edge"
object cat at(0.5, 0.55, 1.0) size=0.4 depth=mid
object rug at(0.5, 0.15, 2.0) size=0.3 depth=back
light key_light at(0.2, 0.8) role=key
light fill_light at(0.8, 0.6) role=fill
light rim_light at(0.5, 0.95) role=rim
palette warm_gray=#8A7F72:0.6 cream=#F2EAD8:0.3 amber=#D9903A:0.1
intent exaggeration=none
```

- `frame(width=, height=)` — 픽셀 크기. 종횡비 계산에 쓴다.
- `field <name>: "<text>" [count=N] [kind=living|object] [motion=static|dynamic]` — 5필드 `subject, action, setting, style, lighting` 순서대로.
- `object <name> at(x,y,z) [size=F] [depth=front|mid|back]` — x·y는 정규화 프레임 좌표(0..1, y 위쪽), z는 선언된 깊이 거리(클수록 멀다). `size`는 프레임 너비 대비 바운딩 박스 너비 비율이며, 박스는 픽셀 기준 정사각형으로 가정한다(높이 비율 = `size × width/height`). 점유율은 그 박스 면적의 프레임 대비 비율이다.
- `light <name> at(x,y) role=key|fill|rim` — 광원은 프레임 밖에 있을 수 있다.
- `palette <color>=<비중> ...` 또는 `palette <color>=#RRGGBB:<비중> ...` — 비중 합은 1이어야 한다. 이름만 있는 선언(구형식)은 hex 없이 보존되지만 `palette_hex` warning이 뜬다(framecheck로 넘길 때 hex 필수). 색공간은 예약 토큰 `colorspace=<이름>`으로 선언하며 기본 `srgb`, 모르면 `colorspace=unknown`으로 명시한다(추측 금지).
- `intent exaggeration=declared|none [means=lens|form]` — 의도된 불일치(과장)의 선언. `declared`면 수단(`lens`/`form`)까지 선언해야 한다.

전체 예시: [`examples/example.sf`](examples/example.sf)

## 판정 목록 (canvaslint)

| 규칙 | 심각도 | 내용 |
|---|---|---|
| `syntax` / `unsupported` | error | 줄 단위 문법·의미 오류(줄번호 포함), 판정 못 한 줄 수집 |
| `frame` | error | 프레임 선언 존재·양수 치수 |
| `fields_present` / `fields_order` | error | 5필드 누락, 선언 순서 |
| `count_consistency` | error | `count=`와 본문의 명시 수치·수량어·단수/복수 표기 일관성 (아래 한계 참조) |
| `subject_declaration` / `action_declaration` | warning | subject의 `count=`/`kind=`, action의 `motion=` 미선언 |
| `object_in_frame` | error / warning | 중심이 프레임 밖이면 error, 박스가 가장자리를 걸치면 warning(의도된 크롭인지 확인) |
| `object_occupancy` / `total_occupancy` | error / warning | 오브제별·전체 점유율. 합계 100% 초과는 박스 겹침 필연 |
| `object_overlap` | warning | 겹치는 박스 쌍과 가림 순서(z 작은 쪽이 가림). 같은 z면 가림 순서 모호 |
| `depth_order` | error | `depth=` 라벨이 z 순서와 모순 |
| `object_size` / `object_depth` | warning | `size=`/`depth=` 미선언이면 그 항목은 판정 안 함을 명시 |
| `lights_present` / `light_key` / `light_role` | warning / error / error | 광원 부재, key 광원 누락, 역할 미선언 |
| `light_role_duplicate` / `light_role_missing` | error(key 중복)·warning | 역할 중복·fill/rim 누락 |
| `palette_present` / `palette_sum` | warning / error | 팔레트 부재, 비중 합 = 1 (±0.001) |
| `palette_hex` / `palette_colorspace` | warning | 이름만 선언돼 hex 없음(framecheck 인계 시 hex 필수), 색공간이 `srgb`가 아님(변환 안 함) |
| `intent_declared` | warning(부재) / error(모순) | 의도 미선언, `declared`인데 수단 없음, `none`인데 수단 있음 |
| `intent_consistency` | warning | `exaggeration=none`인데 한 오브제가 프레임의 65% 이상 점유 |

`check(dsl)`은 문법/의미 검사만 한다. 팔레트 합, 프레임 밖 오브제, 필드 누락 같은 판정은 `evaluate()` 몫이다.

## 한계 (정직한 상한)

- **명세 완전성까지만 판정한다.** 통과는 "명세가 완전하고 자기일관적이다"라는 뜻이며, 생성 모델이 그 명세를 따를 것이라는 보장이 아니다. 프롬프트가 결과를 보장한다는 주장은 이 엔진의 판정 범위 밖이다.
- 결과 이미지의 픽셀은 보지 않는다. 결과가 명세와 맞는지는 framecheck(측정층) 몫이고, 그중에서도 측정 가능한 부분만이다. 분위기·미학·상징은 판정 불가이며 선언 강제와 기록 분리까지만 가능하다.
- `count_consistency`는 명시 수치(숫자·수량어)와 분명한 단수/복수 표기(예: "a single", "여러", "한 마리")만 본다. 영어 복수형 어미 같은 형태 추측은 하지 않으므로, 표기가 애매하면 통과할 수 있다.
- 오브제 박스는 정사각형 가정이다. 실제 실루엣 점유율·가림은 선언 박스 기준 근사다.
- 광원 역할 누락 중 fill/rim은 warning이다. 단일 key 광원 구도는 정당할 수 있어, 부재가 의도인지 누락인지 엔진이 확정하지 않는다.

## 테스트 실측

2026-12-18 로컬 실행: `python3 test_stillframe.py` → **25/25 passed, ALL PASS**.

포함 케이스: 통과 명세(error·warning 0), 필드 누락 실패, 필드 순서 실패, 프레임 밖 오브제 실패, 팔레트 합 오류 실패, key 광원 누락·역할 미선언 실패, count 표기 불일치 2종 실패, depth 라벨/z 모순 실패, 수단 없는 과장 선언 실패·수단 있는 선언 통과, unsupported 줄 수집·실패, `check()` 줄번호 오류 2종과 판정 범위 분리, verdict/1 shape, canonical 팔레트 export, 이름만 있는 팔레트 하위호환+`palette_hex` warning, 잘못된 hex 문법 오류, `colorspace=unknown` 보존.

## 공통 스키마 (verdict/1)

stillframe·canvaslint·framecheck·choreo가 같은 판정 스키마를 쓴다. `evaluate()` 결과:

```json
{"schema": "verdict/1", "tool": "stillframe", "passed": true,
 "lint": [{"rule": "palette_sum", "ok": true, "severity": "error", "detail": "..."}],
 "errors": [], "warnings": [],
 "palette": [{"name": "warm_gray", "hex": "#8A7F72", "share": 0.6, "colorspace": "srgb"}],
 "unsupported": [], "summary": {}}
```

- `lint[]` 항목: `{rule, ok, severity, detail, line?}`. `severity`는 SARIF 2.1.0 `level` 어휘(`error|warning|note|none`)만 쓰며 `warn`은 출력하지 않는다. `errors`/`warnings`는 실패한 lint 항목 목록이다.
- 도구별 추가 필드(`palette`, `unsupported`, `summary` 등)는 허용된다. 객체 형태는 MCP `outputSchema`/`structuredContent`에 그대로 실을 수 있는 JSON 객체다.
- 팔레트 canonical: `[{name?, hex: "#RRGGBB", share, colorspace}]`. hex는 CSS Color 4 hex(sRGB). 이름만 있는 선언은 hex 없이 보존하되 framecheck 인계 시 hex가 필수임을 `palette_hex` warning으로 알린다. `colorspace`는 이름 문자열 선언이며 기본 `srgb`, 모르면 `unknown`을 명시하고 추측하지 않는다.

근거 출처:

- severity 어휘: SARIF 2.1.0 `level` (`error|warning|note|none`) — https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html
- 판정 객체 형태: MCP `outputSchema`(JSON Schema 2020-12) + `structuredContent` 객체 — https://modelcontextprotocol.io/specification/2025-06-18/server/tools , https://json-schema.org/draft/2020-12/schema
- 팔레트 hex: CSS Color 4 hex 표기(sRGB) — https://www.w3.org/TR/css-color-4/#hex-notation
- 색공간은 이름 문자열로 선언하고 추측 금지, 모르면 `unknown` 명시 (ASWF Color Interop ID, ACES AMF 사이드카) — https://www.openworkflowgraph.org/color
- OCIO config 버전 고정, 전 도구 동일 config가 단일 진실원 — https://divfx.tashitrieu.com/wiki/color-management/
- 개발자 실무: ESLint JSON(ruleId/severity/line/message) + SARIF formatter 병행, CI 게이트는 exit code — https://www.rushis.com/sarif-the-universal-translator-for-code-scanners/

## 추적·컴파일·검수 경계 (2026-12-18 보강)

- 팔레트 `share` 등 수치는 choreo `prompt_compile`이 구간 표현으로 번역하고 손실은 `unsupported`에 기록한다. 선언에는 `trace_id`와 스킬 팩 커밋 해시(`skill_packs`)를 남긴다.
- 공통: `trace/1` ID(`beat:>shot:>dsl:>frame:>check:`)로 단계 연결, `line`은 힌트일 뿐이다. 재현 메타데이터에는 모델·시드와 함께 스킬 팩 커밋 해시(`skill_packs: repo@<40자리 hex>`)를 기록하고 canvaslint가 검사한다.
- 선언→프롬프트 번역은 choreo `prompt_compile` 층이 맡고, 번역 손실은 `unsupported`로 기록한다. 생성 후 검수는 framecheck 프록시(팔레트·OCR·해상도·색상 마스크 접촉/관통/대형 점유)까지이며, 못 재는 구간은 `human_review`로 표시해 사람 눈이 메운다. 검출→재생성은 자동 루프가 아니라 결정 단계다.

## License

PolyForm Noncommercial 1.0.0. 전문은 [`LICENSE`](LICENSE) 참조.

Commercial use is permitted only with a K-Prompt purchase receipt and prior written permission from the copyright holder.
상업 이용은 k-prompt 구매 영수증이 있고 저작권자 서면 허가를 받은 경우에만 가능하다.
