# searchpro-py-demo

**Search-Pro Text-to-SQL 신뢰 파이프라인의 Python 재구현 데모**

원본: [dingmon1019/Search-Pro-Text-to-SQL](https://github.com/dingmon1019/Search-Pro-Text-to-SQL) (C#)

## 왜 만들었나

원본 Search-Pro는 실무 C# 코드라서 공개 리포에는 sanitized snapshot(문서 + mock 스키마)만 올라가 있습니다.
"문서만 있고 돌아가는 코드는 없다"는 상태를 해소하기 위해, 핵심 신뢰 패턴을 **Python으로 처음부터 재구현**해
실제로 실행·검증 가능한 형태로 만든 것이 이 리포입니다.

- 실제 회사 코드/스키마는 단 한 줄도 포함하지 않습니다. 스키마는 원본 public 리포의
  `docs/mock-schema.sql`과 동일한 mock(`mock_entities`, `mock_observations`)만 사용합니다.
- 외부 의존성 없이(표준 라이브러리 + SQLite in-memory) 바로 실행됩니다.

## 핵심 원칙 3가지

1. **LLM은 SQL을 직접 쓰지 않는다.** LLM(또는 규칙 엔진)은 `SemanticPlan`(JSON)만 산출하고,
   SQL은 서버 측 renderer가 결정적으로 렌더링합니다. (`planner.py` -> `renderer.py`)
2. **모든 게이트는 fail-loud.** 플랜 단계에서 스키마 그라운딩 검증, SQL 단계에서
   read-only 강제 + 식별자 그라운딩 검증을 통과해야만 실행됩니다. 실패는 코드와 사유를 남기고 차단됩니다.
   조용한 폴백도 금지: 어떤 플래너가 왜 선택됐는지 trace에 항상 기록됩니다. (`validator.py`)
3. **답이 아니라 유도 과정을 반환한다.** 모든 응답은 `QueryTrace`
   (질문 -> 플래너 -> 플랜 -> 플랜 게이트 -> SQL -> SQL 게이트 -> 실행 결과)로,
   사람이 각 단계를 직접 검증할 수 있습니다. (`trace.py`)

## 아키텍처

```mermaid
flowchart LR
    Q["자연어 질문"] --> P["Planner<br/>RuleBased 또는 Anthropic(LLM)"]
    P -- "SemanticPlan (JSON)" --> PG{"Plan 게이트<br/>스키마 그라운딩"}
    PG -- "clarify / reject / 차단" --> S["중단 + 사유 기록"]
    PG -- 통과 --> R["SQL Renderer<br/>(LLM은 SQL을 쓰지 않음)"]
    R --> SG{"SQL 게이트<br/>read-only + 식별자 그라운딩"}
    SG -- 차단 --> S
    SG -- 통과 --> E["SQLite Executor<br/>mock 데이터"]
    E --> T["QueryTrace<br/>질문→플랜→SQL→검증→결과"]
```

| 모듈 | 역할 |
|---|---|
| `schema.py` | mock 스키마 카탈로그(그라운딩의 기준 진실) + 시드 SQL |
| `planner.py` | `SemanticPlan` + `RuleBasedPlanner`(API 불필요) + `AnthropicPlanner`(선택) |
| `renderer.py` | 플랜 -> SQL 결정적 렌더링, 미지의 measure/컬럼은 즉시 에러 |
| `validator.py` | 플랜 게이트 + SQL 게이트(mutation 토큰 거부, 미지 테이블/컬럼 거부) |
| `executor.py` | SQLite in-memory 실행, 0행 결과에 경고 플래그, crosstab 피벗 |
| `trace.py` | 사람이 검증 가능한 `QueryTrace` 출력(text/JSON) |
| `cli.py` | 파이프라인 오케스트레이션 + CLI |

## 실행법

Python 3.10+ 필요. 외부 패키지 없이 동작합니다.

```bash
# uv 사용 시
uv run python -m searchpro "How many observations are there by region?"

# 또는 pip
pip install -e .
python -m searchpro "How many observations are there by region?"

# 소스에서 바로 (설치 없이)
PYTHONPATH=src python -m searchpro "How many observations are there by region?"
```

예시:

```bash
python -m searchpro "Crosstab of entities by region across topic"
python -m searchpro "How many observations are there by region in the East?"   # 0행 -> 경고
python -m searchpro "Delete all observations"                                  # -> REJECTED
python -m searchpro "Show me the data"                                         # -> CLARIFY
python -m searchpro --json "How many observations in the North?"
```

출력 예 (`QueryTrace`):

```
================================================================
SEARCH-PRO PY DEMO -- QUERY TRACE
================================================================
[1] question   : How many observations are there by region?
[2] planner    : rule-based
    note       : RuleBasedPlanner (fallback -- AnthropicPlanner unavailable: ...)
[3] plan       : shape=grouped
    row_axes   : ['region_name']
    measure    : count_observations
    filter     : {}
[4] plan gate  : OK
[5] sql        :
    SELECT e.region_name, COUNT(o.observation_id) AS observation_count
    FROM mock_entities e
    JOIN mock_observations o ON o.entity_id = e.entity_id
    GROUP BY e.region_name
    ORDER BY e.region_name
    LIMIT 500
[6] sql gate   : OK
[7] result     : 3 row(s)
    region_name | observation_count
    ------------+------------------
    North       | 2
    South       | 2
    West        | 1
[*] status     : ANSWERED
================================================================
```

### LLM 플래너 켜기 (선택)

```bash
pip install -e ".[llm]"          # anthropic SDK 설치
export ANTHROPIC_API_KEY=...     # 키 설정
python -m searchpro --planner anthropic "..."
```

`AnthropicPlanner`는 strict tool use로 `SemanticPlan` JSON 스키마를 강제하며, 이때도 SQL은
서버 측 renderer가 렌더링하고 동일한 게이트를 통과해야 합니다. 키/SDK가 없으면
`--planner auto`(기본)는 RuleBased로 폴백하되 **폴백 사유를 trace에 반드시 기록**하고,
`--planner anthropic`을 명시한 경우에는 폴백 없이 즉시 실패합니다.

## Failure taxonomy 테스트

원본 리포의 8종 실패 분류를 pytest로 재현했습니다 (`tests/test_failures.py`).
anthropic SDK/키 없이 전부 통과합니다.

| # | 분류 | 이 데모의 방어 지점 |
|---|---|---|
| 1 | Wrong table | SQL 게이트: 카탈로그에 없는 테이블 거부 (`UNKNOWN_TABLE`) |
| 2 | Wrong column | SQL 게이트: 미지 식별자 거부 (`UNKNOWN_COLUMN`) |
| 3 | Invalid join | SQL 게이트: 존재하지 않는 조인 키 거부 |
| 4 | Aggregation error | 플랜 게이트: 미지 measure 거부 + renderer fail-loud |
| 5 | Hallucinated schema | 플랜 게이트: 존재하지 않는 컬럼 참조 시 렌더링 전 차단 |
| 6 | Unsafe query | SQL 게이트: mutation 토큰/다중 문장 거부 + 플래너 단계 reject |
| 7 | Ambiguous question | 플래너: `clarify` shape로 재질문 (SQL 미생성) |
| 8 | Zero-row misleading result | 실행기: 0행 결과에 `ZERO_ROWS` 경고 플래그 |

```bash
pip install -e ".[dev]"
pytest
```

## 원본과의 차이

- 원본은 C# / 실서비스 연동(세션 기반 SQL unlock, 화면 컨텍스트 등)까지 포함하지만,
  이 데모는 신뢰 파이프라인의 골격(plan -> render -> validate -> execute -> trace)만 재구현했습니다.
- crosstab은 SQLite에 PIVOT이 없어 long-format GROUP BY 후 Python에서 피벗합니다.
- RuleBasedPlanner는 데모용 최소 키워드 매칭입니다. 실제 플래닝 품질은 LLM 플래너 몫이고,
  이 리포의 초점은 "LLM이 무엇을 하든 게이트가 지켜준다"는 구조입니다.
