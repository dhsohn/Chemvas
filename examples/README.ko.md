# 예제

[English](README.md)

샘플 반응식, 시작 예제 파일, 재현 가능한 출판용 레시피입니다.

## 출판 전 점검

Chemvas를 설치한 Python 환경에서 저장소 루트로 이동해 실행합니다. 여러 그림을 점검하려면 `--output-dir` 앞에 CDXML 파일을 나열하세요.

```sh
python examples/publication_preflight.py examples/first-scheme.cdxml --output-dir preflight-out --width-mm 84 --min-font-pt 6 --max-height-mm 120
```

기본 폭은 84 mm, 최소 글자 크기는 6 pt입니다. 높이 제한은 `--max-height-mm`을 지정한 경우에만 적용합니다. 세 값은 모두 양의 유한한 수로 지정하고, 투고할 학술지의 기준에 맞춰 조정하세요.

새 출력 폴더에서 번호순 SVG와 `report.json`을 확인하세요. 표준 출력에도 같은 JSON이 표시됩니다. `figures`에서 `issues`를 보면 겹친 항목과 위치, 가장 작은 글자의 대상과 크기, 높이 초과 여부를 확인할 수 있습니다.

| 상태 | 의미 |
| --- | --- |
| `pass` | 지정한 검사에서 문제를 찾지 못했습니다. 모두 통과하면 종료 코드는 `0`입니다. |
| `review` | 겹침, 용지 밖 배치, 가려진 결합·원자가 초과·고르지 않은 결합 길이 같은 그림 경고, 작은 글자 또는 높이 초과를 확인하세요. 오류가 없으면 종료 코드는 `1`입니다. |
| `error` | 해당 그림의 점검에 실패해도 다음 파일을 처리합니다. 오류가 하나라도 있거나 실행 인자가 잘못되면 종료 코드는 `2`입니다. |

그림별 크기는 SVG에 기록된 실측값입니다. 반올림 때문에 지정한 폭과 조금 다를 수 있습니다. 권장 폭은 추정값이므로 크기를 바꾼 뒤 다시 검사하세요. 검사 실패 시 확인하지 못한 파일이 남을 수 있으므로 보고서에 표시된 SVG만 사용하세요.

측정 가능한 글자가 없으면 `minimum_font_pt`는 `null`입니다. 이미지 속 글자, 화학적 정확성, 시각적 완성도는 직접 검토하세요.

## 레이아웃 겹침 보정

저장소 루트에서 CDXML 파일 하나와 새 출력 폴더를 지정해 실행합니다. 기본 설정에서는 원본 파일과 화학 구조를 바꾸지 않고 기존 레이아웃 겹침을 줄이기 위해 주석을 주변으로 조금씩 옮겨 봅니다.

```sh
python examples/repair_figure.py drawing.cdxml --output-dir repair-out
```

선택 옵션은 `--max-rounds`(기본 `4`), `--width-mm`(`84`), `--min-font-pt`(`6`), `--max-height-mm`, `--proposer`입니다. 초기 그림과 모든 후보에 같은 고정 검사 기준을 적용합니다. 새 문제를 만들지 않고 기존 문제(코드와 대상 항목 기준, 범위 값은 무시)를 확실히 줄였으며 검증을 통과한 개선안만 `repair-out/revised.cdxml`로 저장합니다. 통과, 라운드 소진 또는 지원되지 않는 문제에서 멈추며, `status`, `structure_verified`, `history`, `initial`, `final`을 담은 `report.json`을 저장하고 표준 출력에도 같은 JSON을 출력합니다.

| 상태 | 종료 코드 | 의미 |
| --- | --- | --- |
| `pass` | `0` | 고정 검사에서 남은 레이아웃 문제가 없습니다. `revised.cdxml`이 있으면 사용하고, 화학적 정확성과 외관은 별도로 검토하세요. |
| `review` | `1` | 문제가 남았거나 라운드가 소진되었거나 지원되지 않는 문제가 있습니다. 직접 검토해야 하며, `structure_verified`가 `true`이고 파일이 생성된 경우에만 `revised.cdxml`을 사용하세요. |
| `error` | `2` | 인자 오류, 기존 출력 폴더 충돌 또는 검사·검증 실패입니다. 안전하게 중단되며 `revised.cdxml`은 생성되지 않습니다. |

저장된 편집 정보와 CDXML 양쪽에서 허용한 주석 위치 외의 변경을 검사합니다. 이동한 번호가 올바른 구조를 가리키는지 직접 확인하세요. 지정한 실행 파일에는 구조와 주석 내용이 전달됩니다.

`--proposer`에는 셸 없이 제한 시간 안에 직접 실행되는 신뢰할 수 있는 로컬 실행 파일을 지정하세요. 스크립트 자체는 외부 서비스가 필요 없습니다. 각 라운드의 표준 입력으로 `round`, `inspection`, `figure`, `history`(거부된 문제를 포함한 이전 라운드 결과), `settings`, `allowed_note_indices`를 담은 JSON 객체 하나가 전달됩니다.
표준 출력에는 현재 `source_sha256`에 묶이고 `allowed_note_indices`의 주석만 유한한 좌표로 옮기는 `move_note` 작업만 포함한 `chemvas-graph-patch` JSON 객체 하나를 반환해야 합니다. 해시값은 `inspection.source_sha256`에서 복사하세요.

`{"format":"chemvas-graph-patch","version":1,"source_sha256":"<sha256>","operations":[{"op":"move_note","note_index":0,"x":120,"y":80}]}`

## 반응식 레이아웃 표준화

저장소 루트에서 새 출력 폴더를 지정해 단순한 Chemvas 스냅샷 반응식에 `examples/repair_scheme.py`를 실행합니다. 직선 수평 오른쪽 화살표 하나(위·아래에 연결된 조건은 함께 이동)와 양쪽의 분자 성분 두 개만 있으며 자유 주석이나 다른 도형이 없는 반응식을 지원합니다.

```sh
python examples/repair_scheme.py examples/first-scheme.cdxml --output-dir scheme-out --width-mm 60 --min-font-pt 6
```

선택 옵션은 `--width-mm`(`84`), `--min-font-pt`(`6`), `--max-height-mm`, `--gap`(`12`), `--min-gap`(`4`), `--max-gap`(`24`와 `--gap` 중 큰 값), `--max-rounds`(`4`), `--proposer`입니다. 간격은 도면 단위이며 글자 크기는 편집하지 않고 고정된 폭·글자 크기·높이 기준은 완화하지 않습니다. 매 시도는 변경되지 않은 원본에서 `layout-document`로 화살표와 연결된 조건을 가운데 두고 간격 균형, 구조 정렬, 실제 글자 크기에 맞춘 조밀한 배치를 적용한 뒤 구조 불변성과 원래 기준을 검증합니다. 기본 탐색은 지정한 간격으로 시작해 글자가 너무 작으면 `--min-gap` 쪽으로 줄이고 너무 높으면 `--max-gap` 쪽으로 넓힙니다.

종료 코드는 `0`(`pass`), `1`(`review`), `2`(`error`)이며, 표준 출력에 JSON을 표시하고 `status`, `structure_verified`, `initial`, `final`, `history`를 담은 `report.json`을 저장합니다. 검증을 통과한 결과에만 새 출력 폴더에 `revised.cdxml`을 저장하며 원본 파일은 덮어쓰지 않습니다.

`--proposer`에는 셸 없이 제한 시간 안에 직접 실행되는 신뢰할 수 있는 로컬 실행 파일을 지정하세요. 각 라운드의 표준 입력으로 `round`, `inspection`, `figure`, `scheme`, `history`, `settings`, `source_sha256`을 담은 JSON이 전달되며, 표준 출력은 현재 해시와 일치하고 지정 범위 안의 유한한 간격을 담은 `{"source_sha256":"<sha256>","gap":8}`만 허용하고 오래되거나 잘못된 응답은 거부합니다.

다른 종류의 화살표, 추가 성분, 자유 주석, 도형, 오비탈, 괄호 또는 Chemvas 스냅샷이 없는 문서는 `review`로 중단됩니다. `obscured-bond`, `overvalent-atom`, `uneven-bond-length`, `hidden-carbon`처럼 구조 내부의 그림 경고도 간격 조정으로 바뀌지 않으므로 `unsupported_reason`과 함께 `review`로 중단됩니다. 실행 파일에 점검 결과, 그림 정보, 구조가 전달되므로 신뢰할 수 있는 코드만 사용하고 화학적 정확성, 조건 표기, 가독성, 외관은 별도로 검토하세요.

## 다단계 반응식과 독립된 여러 행

A → B → C처럼 여러 단계가 이어지거나 여러 행이 독립된 반응식에는 기존 명령에 `--layout PLAN.json`을 추가하세요. 생략하면 기존 단일 행 처리 방식이 유지됩니다.

```sh
python examples/multistep_example.py --output-dir demo
python examples/repair_scheme.py demo/source.cdxml --layout demo/layout.json --output-dir checked --width-mm 160 --min-font-pt 6
```

사용자가 직접 작성한 신뢰할 수 있는 행만 사용하세요. 원자 ID는 `inspect-document`에서 복사하고 저장된 화살표 인덱스는 반응 순서대로 나열하세요. `source_sha256`에는 원본 CDXML 파일의 바이트 전체로 계산한 SHA-256을 넣으세요. 추가 필드는 허용되지 않습니다.

`{"format":"chemvas-scheme-layout","version":1,"source_sha256":"<sha256>","rows":[{"blocks":[{"atoms":[0,1]},{"atoms":[2,3]},{"atoms":[4,5]}],"arrows":[0,1]}]}`

각 행에는 블록이 두 개 이상 필요합니다. 블록마다 연결 성분 하나를 통째로 넣고 인접한 블록 사이에 화살표를 하나씩 지정하세요. 전체 행을 통틀어 모든 원자와 화살표를 정확히 한 번씩 사용하세요. 라벨이 연결된 일반 수평 오른쪽 단일 화살표만 지원합니다. Chemvas 스냅샷이 필요하며 자유 주석, 도형, 오비탈, 괄호는 지원하지 않습니다.

매 시도마다 `rows`를 그대로 `layout-document`에 전달해 화살표 순서를 유지하고 열 수가 같은 행끼리 열을 맞춥니다. 반응을 추측하지 않습니다. 기존 `verify_scheme` 검사와 고정된 폭·높이·글자 크기 기준을 그대로 적용합니다.
`--layout`을 사용할 때만 행 간격을 추가로 조절할 수 있습니다. `--row-gap`(기본 `30`)과 `--min-row-gap`(기본 `6`)은 도면 단위로 양수를 지정하세요. 이때만 `--proposer`의 표준 출력 JSON `{"source_sha256":"<sha256>","gap":8}`에 `"row_gap":24`를 추가할 수 있습니다. 간격 변경만 제안할 수 있습니다.

## 분기와 합류가 있는 반응 경로

분기와 합류, 연속 단계, 독립된 여러 행이 있는 반응식에는 `repair_route.py`를 사용하세요. 지정한 경로를 배치하며 합성 경로를 예측하지 않습니다. 출력 폴더는 각각 새로 지정하세요.

```sh
python examples/branching_example.py --output-dir demo-route
python examples/repair_route.py demo-route/source.cdxml --layout demo-route/route.json --output-dir checked-route --width-mm 160 --min-font-pt 6
```

예제에서 생성한 `route.json`은 `chemvas-route-layout` 버전 1을 사용합니다. `source_sha256`에는 원본 CDXML 파일의 바이트 전체로 계산한 SHA-256을 넣으세요. 모든 인덱스는 0부터 시작합니다.
`blocks`에서는 각 연결 성분의 전체 원자를 `atoms`에 넣고 `column`과 `row`로 정한 서로 다른 칸에 한 번씩 배정하세요. 열 번호는 0부터 연속이어야 하며 행 번호는 0 이상이면 중간에 건너뛸 수 있습니다.
`edges`에서는 저장된 각 `arrow`에 출발 블록과 도착 블록의 인덱스를 `from`과 `to`로 한 번씩 지정하세요. 공유 구조에는 같은 블록 인덱스를 재사용하세요.
오른쪽을 향한 직선 화살표는 바로 다음 열로 이어져야 합니다. 같은 행이면 수평으로, 행 번호가 커지면 오른쪽 아래로, 작아지면 오른쪽 위로 향해야 합니다.

`notes`에서는 자유 주석마다 `note`를 한 번씩 지정하세요. `block` 또는 `arrow`에 연결하고 `side`를 `above`나 `below`로 정하거나 저장된 도면 좌표계의 절대 좌표 `x`, `y`를 넣으세요. 같은 대상의 같은 쪽에 붙인 주석은 위아래로 쌓입니다.
라벨이 없는 단일 화살표를 사용하고 반응 조건은 자유 주석으로 지정하세요. 편집용 중간 파일 `revised.cdxml`은 평행 이동으로 분자 구조와 주석 서식, 화살표 벡터를 보존합니다. 출판용 `publication.svg`와 교환용 `publication.cdxml`에는 공통 줄기와 둥근 90도 호, 끝의 채운 화살촉을 사용합니다. 한 지점에서 위아래로 각각 한 갈래씩 분기할 수 있습니다. 교환용 파일은 원래의 분자 표현(일부는 내장 이미지)을 유지하며 Chemvas 스냅샷은 포함하지 않습니다. 재편집용 원본을 보관하세요. 두 배치 모두 출판 전 검사를 통과해야 합니다.
Chemvas 네이티브 스냅샷이 필요합니다. 추가 기호, 도형, 오비탈, 괄호, 원근 표현, 계산 계획은 지원하지 않습니다. 구조 내부의 그림 경고가 있으면 라운드를 시작하기 전에 `review`로 중단됩니다.

각 라운드에서 불변성을 검증한 뒤 출판 전 점검을 실행합니다. 폭, 최소 글자 크기, 선택 사항인 `--max-height-mm` 기준을 유지하면서 점검 결과에 따라 간격을 조정하세요. 기본값은 `--gap 16 --row-gap 24 --max-rounds 4`입니다.
`--proposer`에는 신뢰할 수 있는 실행 파일만 지정하세요. 각 라운드의 점검 결과를 표준 입력으로 받고 표준 출력에는 `{"source_sha256":"<sha256>","gap":16,"row_gap":24}` 형식의 JSON만 반환해야 합니다.

## 출판 그림 갤러리

모든 샘플 PNG 그림은 600 DPI로 출력되었습니다.

### 분자 쌍
베이스라인이 정렬된 캡션과 첨자 식별자를 포함한 두 아니솔 구조입니다. [PNG 다운로드](publication-pair.png).

![Two anisole drawings with aligned captions](publication-pair.png)

### 독립적인 분자 파트
단일 캡션을 공유하며 독립적으로 정렬된 두 분자 파트입니다. [PNG 다운로드](publication-independent-parts.png).

![Independently aligned molecular parts with a shared caption](publication-independent-parts.png)

### 두 행 비교
일관된 열 너비와 라벨 화살표를 갖춘 두 줄 반응식입니다. [PNG 다운로드](publication-comparison.png).

![Two symbolic input-output rows with aligned columns](publication-comparison.png)

이 그림들을 직접 생성하거나 수정하려면 [출판 그림 레시피](../docs/PUBLICATION_SCHEMES.ko.md)를 참고하세요.

## 시작하기

[first-scheme.cdxml](first-scheme.cdxml)를 **File ▸ Open**으로 열어 바로 편집해 볼 수 있습니다.
[따라 그리기](../docs/FIRST_SCHEME.ko.md) · [English](../docs/FIRST_SCHEME.md) · [SVG](first-scheme.svg) · [PNG](first-scheme.png).

- 열기, 편집, 그림 출력은 `pip install chemvas`로 동작합니다.

## 출시 검증 문서

[공개 CDXML 예제 다섯 개](release-validation/README.ko.md)로 저장·재열기·표기·그룹·이미지·
네이티브 XML을 확인합니다. 각 출시 대상에서 같은 문서의 사본을 사용합니다.
