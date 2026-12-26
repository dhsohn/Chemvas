# Chemvas 에이전트 CLI

[English](AGENT_CLI.md)

Chemvas는 GUI 창을 띄우지 않고 문서 작업을 자동화하는 헤드리스 CLI를 제공합니다. 스크립트나 외부 도구는 명령줄에서 문서를 직접 검사, 생성, 패치 수정, 검증, 렌더링할 수 있습니다.

## 명령 파이프라인

```mermaid
flowchart LR
    compose["compose-document<br/>Composition v1–v3 JSON"] --> doc[("scheme.cdxml")]
    template["insert-template"] --> doc
    desktop["데스크톱 앱<br/>File ▸ Save"] --> doc
    doc --> inspect["inspect-document<br/>정확한 SHA-256 + 원자 ID"]
    inspect --> patch["apply-patch<br/>Graph Patch v1"]
    inspect --> layout["layout-document<br/>반응식 배치"]
    patch --> revised[("새 .cdxml")]
    layout --> revised
    revised --> check["check-layout<br/>경고, exit 0/1/2"]
    revised --> render["render-document<br/>SVG · PDF · PNG"]
```

CLI 작업의 기본 동작 원칙:
- **비파괴적 파일 생성** — `--output`은 기존 파일을 덮어쓰지 않고 새 파일을 원자적으로 생성합니다.
  하드 링크와 배타적 이름 변경을 모두 지원하지 않는 볼륨에서는 대상 경로와 함께 오류를 표시합니다.
  이 경우 다른 볼륨에 저장한 뒤 복사하세요. [파일 생성 방식](adr/0079-exclusive-publication.md)
- **순수 검사**: `inspect-document`와 `check-layout`은 파일 시스템을 변경하지 않고 구조화된 JSON 보고서만 출력합니다.

## 헤드리스 문서 구성 (Composition)

JSON 매니페스트로부터 다시 편집 가능한 유효한 `.cdxml` 문서를 생성합니다:

```bash
chemvas compose-document scheme.json --output scheme.cdxml
```

`images` 배열을 추가하면 PNG/JPEG 래스터 이미지를 캔버스 객체와 함께 내장할 수 있습니다 (경로는 매니페스트 파일 기준 상대 경로; [이미지 객체](IMAGE_OBJECTS.ko.md) 참고).

### 최소 구성 예시

```json
{
  "format": "chemvas-document-composition",
  "version": 1,
  "atoms": [
    {"id": 0, "element": "O", "x": 72.0, "y": 72.0,
     "explicit_label": true, "formal_charge": -1},
    {"id": 1, "element": "P", "x": 92.0, "y": 72.0,
     "formal_charge": 1}
  ],
  "bonds": [{"a": 0, "b": 1, "order": 1}],
  "notes": [
    {"text": "Condition", "x": 64.0, "y": 108.0,
     "style": {"font_size": 12, "font_weight": 700,
               "italic": false, "color": "#245caa"}}
  ]
}
```

![최소 구성을 렌더링한 모습: 굵은 파란 "Condition" 노트 위의 O⁻–P⁺ 결합](images/cli-compose.png)

- **원자 (Atoms)**: 0부터 시작하는 순차적인 정수 ID를 부여합니다. 선택 속성: `color`, `explicit_label`, `isotope`, `formal_charge`, `radical_electrons`.
  `compose-document`는 결합이 없고 `explicit_label`을 생략한 탄소를 `C` 라벨로 표시합니다(수소는 추론하지 않습니다). 의도적으로 숨기려면 `"explicit_label": false`를 지정하세요. 결합한 탄소는 기본적으로 라벨 없이 그려집니다. [ADR 0088](adr/0088-cli-isolated-carbon.md) 참고.
  새 전하는 원자의 오른쪽 위에 놓습니다. 그 방향의 45도 안에 결합이 있으면 비어 있는 다른 쪽에 놓고, 고리 원자는 고리 바깥쪽을 씁니다. 한 글자 라벨에 붙는 음전하 하나는 글자 위쪽 옆에 두고, 그 자리가 차 있으면 다른 모서리에 둡니다.
  `compose-document`는 왼쪽으로 뻗는 `H3N+`처럼 여러 문자로 된 라벨과 표식의 모양을 오프스크린에서 측정합니다. 새로 붙이는 전하·라디칼 표식에 공간이 더 필요하면 방향을 유지한 채 원자에서 더 멀리 배치합니다. 기존 문서의 표식은 옮기지 않습니다. 다른 요소와는 여전히 겹칠 수 있습니다. [ADR 0089](adr/0089-cli-attached-annotation-spacing.md) 참고.
  `NH2`, `OH`처럼 수소를 포함한 라벨은 보통 `explicit_label`을 생략합니다. 그러면 렌더러가 라벨 방향을 바꾸고(`H2N`) 원소 글자를 원자에 맞추므로 결합이 보입니다. `"explicit_label": true`로 지정하면 라벨이 원자 중심에 놓여 결합을 가릴 수 있습니다.
  전하와 라디칼 필드는 원자 위의 평평한(flat) 정수입니다. 암모늄 치환기처럼 보이는 기는 명시적 라벨과 별도의 전하로 씁니다: `NH3` 같은 명시적 라벨은 원자 하나에 붙는 라벨 하나이며, `formal_charge`가 1이면 별도의 `+` 표시와 함께 그려집니다. Chemvas는 라벨에서 수소 원자를 추론하거나 추가하지 않습니다. 그래프에는 이 라벨에 해당하는 H 원자가 없고 라벨은 표시용 글자일 뿐입니다. 원자 형태는 "패치 작성을 위한 원자 ID 조회"를 참고하세요.
- **결합 (Bonds)**: 원자 ID(`a`, `b`)와 차수(`order`), 선택적 스타일(`style`), 선택적 색상(`color`)을 지정합니다. 결합의 다중도는 `order`가 결정하며, `style`은 그리는 방식만 고르고 생략하면 차수에 따라 `single`, `double`, `triple`이 됩니다. 차수별 유효한 스타일:
  - 모든 차수: `single`, `bold_in`, `bold_center`, `bold_out`. `single`은 차수 2나 3에도 유효합니다. 예를 들어 삽입한 벤젠 고리에는 이중 결합이 세 개뿐이며, 그 세 결합이 차수 2에 스타일 `single`이고 나머지 세 고리 결합은 차수 1입니다.
  - 차수 1만: `wavy`, `hash_plain`, `wedge`, `hash`, `dotted`.
  - 차수 2만: `double`, `double_center`, `double_outer`, `double_left`, `double_either`, `dotted_double`, `dotted_double_center`, `dotted_double_outer`.
  - 차수 3만: `triple`.
- **노트 및 서식 런 (Runs)**: 일반 텍스트(`text`) 또는 개별 서식이 적용된 조각 배열(`runs`)을 사용합니다:

```json
{
  "x": 64, "y": 108, "style": {"font_size": 12},
  "runs": [
    {"text": "TS", "style": {"font_weight": 700, "italic": true}},
    {"text": "2", "style": {"vertical_align": "sub"}},
    {"text": "‡", "style": {"vertical_align": "super", "color": "#075CAD"}}
  ]
}
```

- **전이 상태 괄호 (TS Brackets)**: 괄호 종류와 캔버스 좌표 범위를 지정합니다:

```json
{"bracket_kind": "square_pair", "left": 40, "top": 40, "right": 160, "bottom": 120}
```

지원 종류: `square_pair`, `parentheses_pair`, `braces_pair`, `square_left`, `parenthesis_left`, `brace_left`, `dagger`, `double_dagger`.

### 동위원소 라벨

탄소-13을 그리려면 `compose-document`의 `atoms` 배열에 다음 원자를 넣습니다.

```json
{"id": 0, "element": "C", "isotope": 13, "x": 72.0, "y": 72.0, "explicit_label": true}
```

`compose-document`와 Graph Patch의 `add_atom`에서는 원소 기호 하나와 함께 `isotope`에 양의 정수를 지정합니다. 해당 질량수의 동위원소가 실제로 존재하는지는 검사하지 않습니다. `element`에 `13C`, `[13C]`, `¹³C`를 직접 써도 됩니다. 두 방식을 함께 쓰면 질량수가 일치해야 합니다. 동위원소 라벨은 항상 표시하며 질량수는 위첨자로 그립니다. `D`와 `T`는 각각 `²H`와 `³H`로 정규화합니다.

`inspect-document`는 이 원자를 `"element": "C", "isotope": 13`으로 보고합니다. `apply-patch`의 `update_atom`에서 `"changes": {"isotope": 14}`로 질량수를 바꾸거나 `"changes": {"isotope": 0}`으로 지울 수 있습니다. 0은 수정할 때만 허용합니다. 질량수를 지우면 검사 결과에서 `isotope`가 빠집니다.

새 CDXML로 내보낼 때 탄소-13은 `Element="6" Isotope="13"`으로 기록합니다. 라벨 전체가 동위원소 하나를 나타낼 때만 적용합니다. `13CH3` 같은 사용자 지정 텍스트에서 동위원소를 추론하지 않습니다. 네이티브 클립보드 제한은 그대로 유지됩니다. [ADR 0090](adr/0090-isotope-labels.md) 참고.

외부 CDXML에서 자동으로 생성하는 OH 라벨은 산소의 동위원소 질량을 유지합니다. 그림 출력 시 연결된 그래픽이나 라벨에 없는 전하와 라디칼 점을 임시로 표시합니다. `inspect-document`는 네이티브 `Doublet`과 `Triplet`의 홀전자를 각각 1개와 2개로 셉니다.

`compose-document`와 `apply-patch`는 최종 상태에서 새로 생긴 길이 0인 결합을 거부합니다. 기존 문서를 열어 해당 결합을 수정할 수 있습니다. [ADR 0091](adr/0091-visible-bond-checks.md) 참고.

### SMILES 분자 (버전 3)

Composition 버전 3은 버전 2의 모든 내용을 받으며 `molecules`를 더합니다. 항목마다 SMILES 문자열 하나를 그리므로 원자 좌표를 쓰지 않아도 됩니다:

```json
{
  "format": "chemvas-document-composition",
  "version": 3,
  "molecules": [
    {"smiles": "N[C@@H](Cc1ccccc1)C(=O)O"},
    {"smiles": "C/C=C/C(=O)O"}
  ]
}
```

```bash
chemvas compose-document molecules.json --output molecules.cdxml
```

- `molecules`가 비어 있지 않으면 `atoms`와 `bonds`를 생략할 수 있습니다. 버전 1과 2는 `molecules`를 거부합니다.
- `x`와 `y`는 함께 쓰며, 분자 원자 좌표의 경계 상자 중심을 지정합니다. 모든 항목에 쓰거나 모든 항목에서 생략합니다. 생략하면 분자를 입력 순서대로 `y = 0` 중심선 위에 왼쪽에서 오른쪽으로 놓고, 전체를 `x = 0`에 맞추며, 라벨까지 포함해 결합 길이 두 개만큼 띄웁니다.
- 분자 원자는 명시적 `atoms` 뒤에 SMILES 원자 순서대로 연속된 ID를 받고, 분자 결합은 명시적 `bonds` 뒤에 붙습니다. 명시적 결합은 분자 원자에 연결할 수 없습니다. 원자·결합 개수 제한은 합계에 적용합니다. 분자는 최대 64개, SMILES 문자열은 최대 1,000자입니다.
- 결합은 `settings.bond_length_px` 길이의 케쿨레 형태로 그립니다. 정해진 입체 중심에는 쐐기 또는 해시 결합을 쓰고, 이중 결합의 기하는 SMILES를 따릅니다. 헤테로 원자 라벨은 `explicit_label` 없이 수소를 함께 표시하고(`NH2`, `OH`), 사슬 탄소에는 라벨이 없으며, 고립된 탄소는 수소와 함께 표시합니다(`CH4`). 전하와 라디칼은 원자에 붙은 표식이 됩니다. 동위원소는 동위원소 라벨을 쓰며, `[15NH2]`처럼 라벨이 수소를 감추게 되는 동위원소 원자는 거부합니다. 문서는 `OH`, `NH2`, `SH`를 단일 결합 하나에 붙은 중성 기에만 쓰므로, 전하·라디칼이 있거나 이중 결합으로 붙은 말단 기는 수소를 앞에 쓰고(`H2N`, `HO`) 결합 쪽을 향하도록 돌려 그립니다. `C1CC[NH2+]CC1`처럼 결합이 둘 이상인 원자에 이런 기가 있으면 거부합니다.
- 분자마다 정해진 후보 그림 집합이 있습니다. 명령은 레이아웃 경고가 가장 적은 후보를 고르므로 같은 입력은 같은 출력을 냅니다.
- 쓰기 전에 그린 라벨, 표식, 결합 차수, 쐐기·해시 스타일, 좌표만으로 각 분자를 다시 만들어 SMILES와 비교합니다. 일치하지 않으면 상태 `2`로 끝나며 아무것도 쓰지 않습니다.
- 비어 있거나 해석할 수 없는 SMILES, CXSMILES 확장, 원자 매핑 번호, 더미·쿼리 원자, 배위 결합과 그 밖의 지원하지 않는 결합, 사면체가 아닌 입체 표기는 파일을 쓰지 않고 거부합니다.

이때 보고서에는 항목별 `index`, `smiles`, `first_atom_id`, `atom_count`, 배치 후 `bounds`, `unspecified_stereo`를 담은 `molecules` 배열이 추가됩니다. `unspecified_stereo.atoms`는 SMILES가 정하지 않은 입체 중심이며 일반 결합으로 그립니다. `unspecified_stereo.double_bonds`는 기하가 정해지지 않은 이중 결합의 원자 ID 쌍입니다. 일반 결합으로 그려도 한 이성질체처럼 보입니다. 데스크톱 앱에는 SMILES 입력란이 없습니다. [ADR 0094](adr/0094-smiles-molecules-in-compositions.md) 참고.

## 레이아웃 진단 및 검사

캔버스 요소 간의 겹침 및 용지 경계 초과 여부를 사전 검사합니다:

```bash
chemvas check-layout scheme.cdxml > layout-report.json
```

주요 진단 경고 코드:
- `text-text-overlap`: 텍스트 노트, 원자 라벨, 화살표 라벨 간의 겹침.
- `text-arrow-overlap`: 텍스트와 화살표 선의 충돌. 독립 노트가 일반선·굵은선·점선과 교차하는 경우도 포함합니다.
- `text-bond-overlap` / `atom-bond-overlap`: 텍스트나 원자 라벨이 분자 결합선과 겹침.
- `coincident-atoms`는 서로 다른 원자가 같은 좌표를 쓰는 경우입니다.
- `zero-length-bond`는 결합 양 끝의 좌표가 일치하는 경우입니다.
- `invisible-bond`는 양 끝점이 떨어져 있어도 실제로 그려진 선이나 채움이 없는 경우입니다.
- `hidden-carbon`은 라벨을 생략한 탄소가 두 단일 결합 사이에서 일직선으로 가려진 경우입니다. 결합을 꺾거나 탄소를 표시하세요.
- `obscured-bond`는 결합 양 끝 원자의 라벨이 그 결합을 대부분 가리는 경우입니다. 두 원자 사이 축을 따라 실제로 그려진 잉크를 재며, 잉크가 축의 30% 미만만 덮고 한쪽 끝 라벨이 결합의 절반 이상을 가리면 경고합니다. `NH2`나 `OH` 같은 수소화물 라벨은 `explicit_label`을 생략해 라벨이 결합 쪽으로 돌아가게 하거나 `H2N`, `HO`로 입력하세요. 그 밖에는 결합을 길게 그리세요. 잉크가 전혀 없는 결합은 `invisible-bond`로만 보고하며, 점선 결합은 검사하지 않습니다.
- `overvalent-atom`은 결합 차수의 합이 원소와 전하에 대한 편집기의 보수적 원자가 한도를 넘는 원자입니다. 예를 들어 결합 차수 합이 7인 탄소가 해당합니다. `NH2` 같은 명시 라벨을 포함한 별칭, 라디칼, 금속, 초원자가 원소, 별칭이나 금속과 결합한 원자, 점선 결합을 가진 원자는 검사하지 않습니다. 경고가 없다고 화학적 정확성이 증명되지는 않습니다.
- `uneven-bond-length`는 연결된 구조 안 점선이 아닌 결합 길이 중앙값의 0.4배보다 짧거나 2배보다 긴 결합입니다. 그런 결합이 5개 이상인 구조만 비교합니다. 고리에 속하지 않은 결합과 원자 8개 이하의 독립 고리 결합만 판정하며, 융합·다리·스피로 고리와 더 큰 고리, 점선 결합, 원근 도구로 회전한 구조는 건너뜁니다.
- `bond-bond-overlap`은 원자를 공유하지 않거나 한 원자에서 같은 방향으로 뻗은 두 결합의 획이 겹칠 때 결합 쌍마다 한 번 보고합니다.
- `charge-bond-overlap`: 형식 전하 표시가 인접 결합선과 교차함.
- `charge-atom-overlap`: 원자에 붙은 플러스 또는 마이너스 기호의 획이 해당 원자나 다른 원자의 라벨과 겹칩니다. 기존 교차 임계값을 적용하므로 간격이 좁다는 이유만으로는 경고하지 않습니다.
- `outside-sheet`: 요소가 설정된 캔버스 용지 영역을 벗어남.

대규모 도식에서 용지 경계 초과 여부만 빠르게 검사하려면:

```bash
chemvas check-layout scheme.cdxml --sheet-only > sheet-report.json
```

종료 코드: `0` (정상 통과), `1` (경고 발견), `2` (입력 오류 또는 비정상 실패).

충돌 검사는 그려진 영역의 경계 상자를 공간 인덱스로 좁힌 뒤 실제 경로의
교차를 검사합니다. 배치가 성긴 큰 그림도 모든 객체 쌍의 비용을 미리 부과하지
않고 문서 전체를 검사합니다. 글자 내부의 빈 공간이나 점선의 간격은 충돌로
세지 않습니다. 일반적인 결합 접점은 계속 검사에서 제외합니다.

파일 크기, 객체 수, 텍스트 조판, 공간 탐색, 충돌 후보 쌍과 경로 복잡도에는
계속 제한이 적용됩니다. 한도를 넘으면 종료 코드 `2`와 stderr 오류를 반환하고
불완전한 JSON 보고서를 출력하지 않습니다. `--sheet-only`는 충돌, 분자 기하, 원자가, 결합 길이 검사를 생략하지만
도형 생성에 필요한 한도까지 우회하지는 않습니다.

## 고리 템플릿 삽입

RDKit 없이 CLI를 통해 표준 고리 템플릿을 삽입합니다:

```bash
chemvas insert-template scheme.cdxml --request ring.json --dry-run
chemvas insert-template scheme.cdxml --request ring.json --output ring-added.cdxml
```

```json
{
  "format": "chemvas-template-insertion",
  "version": 1,
  "source_sha256": "<64 lowercase hexadecimal characters>",
  "ring_size": 6,
  "style": "benzene",
  "position": [200, 120],
  "anchor": {"kind": "free"}
}
```

![최소 구성에 벤젠 고리를 추가한 모습](images/cli-insert-template.png)

지원 스타일: `regular` (고리 크기 3~12), `benzene`, `chair`, `chair_flip`, `boat`. 앵커 종류는 `free`(자유 배치), `atom`(특정 원자 부착), `bond`(결합 융합)를 지원합니다.

## 헤드리스 문서 렌더링

GUI 창을 실행하지 않고 터미널에서 고해상도 SVG, PDF, PNG 또는 실험적 CDXML을 바로 생성합니다:

```bash
chemvas render-document graph.cdxml --output layout.svg
chemvas render-document scheme.cdxml --output scheme.svg
chemvas render-document scheme.cdxml --output scheme.pdf --width-mm 174
chemvas render-document scheme.cdxml --output scheme.png --dpi 600
chemvas render-document scheme.cdxml --output journal.svg --width-mm 70 --max-height-mm 120
chemvas render-document scheme.cdxml --output readable.svg --width-mm 174 --min-font-pt 6
chemvas render-document scheme.cdxml --output scheme-transparent.png \
  --background transparent
chemvas render-document scheme.cdxml --output scheme.cdxml --cdxml-label-bindings labels.json
```

조건에 맞는 외부 그래프 전용 CDXML은 ``render-document``에서 RDKit으로 배치됩니다.
모든 원자에 ``p``가 있으면 좌표를 유지하고, 중성 페놀 OH에 ``OH`` 표시만
추가합니다. [ADR 0075](adr/0075-standard-cdxml-graph-depiction.md)를 참고하세요.

- `--dpi`: PNG와 PDF 해상도. 지원 값은 `150`, `300`(기본값), `600`, `1200`이며 다른 값은 거부됩니다. SVG는 이 값을 무시합니다.
- `--width-mm`: 논문 단 너비(1단 84 mm, 2단 174 mm 등)에 맞춰 전체 그림을 비율에 맞게 확대/축소 렌더링합니다.
- `--min-font-pt`: 출력 크기 축소 시 첨자를 포함한 텍스트가 지정한 pt 미만으로 작아지면 출력을 방지합니다.
- `--max-height-mm`: 허용된 세로 높이를 초과하는 그림 출력을 방지합니다.
- `--cdxml-label-bindings`: CDXML 전용. 입력 바이트에 SHA-256으로 결속된 엄격한 JSON sidecar를 읽어 그려진 `Ar`, `Hᵃ` 라벨의 의미를 전달합니다. 자세한 내용은 [CDXML_EXPORT.ko.md](CDXML_EXPORT.ko.md)를 보세요. 형식이 잘못되었거나 결속되지 않았거나 불일치하는 바인딩은 출력 전에 거부합니다.

## Graph Patch v1

문서 전체를 다시 작성하지 않고, 안정적인 원자 ID를 바탕으로 필요한 부분만 수정합니다:

```bash
chemvas inspect-document ring-added.cdxml > inspection.json
chemvas apply-patch ring-added.cdxml patch.json --dry-run
chemvas apply-patch ring-added.cdxml patch.json --output revised.cdxml
```

이중결합을 단일결합으로 줄이고 카보닐기(=O)를 추가하는 패치 예시:

```json
{
  "format": "chemvas-graph-patch",
  "version": 1,
  "source_sha256": "<64 lowercase hexadecimal characters>",
  "operations": [
    {"op": "update_bond", "a": 2, "b": 3,
     "changes": {"order": 1, "style": "single"}},
    {"op": "add_atom", "atom_id": 8, "element": "O",
     "x": 237.32050807568876, "y": 110.0, "color": "#000000", "explicit_label": true},
    {"op": "add_bond", "a": 2, "b": 8, "order": 1,
     "style": "single", "color": "#000000"},
    {"op": "update_bond", "a": 2, "b": 8,
     "changes": {"order": 2, "style": "double"}}
  ]
}
```

![패치 적용 전](images/cli-apply-patch-before.png)

![패치 적용 후: 벤젠 고리에 C=O 추가](images/cli-apply-patch-after.png)

지원 연산: `add_atom`, `update_atom`, `move_atom`, `set_terminal_angle`, `add_bond`, `update_bond`, `remove_bond`, `add_note`, `move_note`, `update_note`.

결합 차수와 표시 스타일을 함께 확인하세요. 예를 들어 `hash_plain`, `wavy`,
`dotted`는 단일 결합에 사용합니다. 이중 결합에서 입체화학이 미정이면
`double_either`를, 점선 위치를 지정하려면 `dotted_double` 또는
`dotted_double_outer`를 사용하세요. 차수를 바꿀 때 기존 스타일과 호환되지
않는다면 같은 연산에 두 필드를 함께 지정하세요. 파일을 쓰기 전에
`--dry-run`으로 패치를 검증할 수 있습니다.

가져온 CDXML에서 `move_atom`을 실행하면 원자를 `represent`로 참조하는 전하
기호도 함께 이동합니다. 가까이 있는 그래픽을 거리만으로 연결하지는 않습니다.
새 노트의 회전 각도는 CDXML 텍스트 객체에 기록하며 첫 줄의 빈 줄도 보존합니다.

### 노트 생성과 편집

`inspect-document`는 저장된 텍스트·HTML·좌표·회전을 담은 `notes`,
`note_count`, `next_note_index`를 반환합니다. `note_index`는 정확히 그 저장
스냅샷에서 0부터 세는 순서이며 영구 ID가 아닙니다. 검사 결과의 `source_sha256`을
복사하고 문서를 수정해 저장한 뒤에는 다시 검사하세요. 이 조건은
`patch_contract`에도 표시됩니다.

기존 노트가 하나인 문서에서는 `next_note_index`인 `1`을 사용합니다:

```json
{
  "format": "chemvas-graph-patch",
  "version": 1,
  "source_sha256": "<64 lowercase hexadecimal characters>",
  "operations": [
    {"op": "add_note", "note_index": 1,
     "note": {"x": 64, "y": 140, "text": "Condition",
              "style": {"font_size": 12, "color": "#245caa"}}},
    {"op": "move_note", "note_index": 0, "x": 80, "y": 108},
    {"op": "update_note", "note_index": 1,
     "content": {"style": {"font_size": 12}, "runs": [
       {"text": "TS", "style": {"font_weight": 700}},
       {"text": "2", "style": {"vertical_align": "sub"}}
     ]}}
  ]
}
```

- `add_note`는 현재 다음 인덱스에 추가합니다. 같은 패치에서 앞서 추가한 노트도
  계산합니다. `note`는 구성 명령과 같은 `x`, `y`, `text` 또는 `runs`, 선택적
  `style`과 `rotation`을 받습니다.
- `move_note`는 `x`, `y`만 바꿉니다. 저장된 텍스트·HTML, 회전, 노트 순서와
  그룹 참조를 그대로 보존합니다.
- `update_note`는 `text` 또는 `runs`와 선택적 기본 `style`로 내용과 서식 전체를
  교체합니다. 생략한 서식은 구성 명령의 기본값을 사용하며 이전 서식을 상속하지
  않습니다. 색이나 글꼴만 바꾸더라도 원하는 전체 내용을 전달하세요. 좌표·회전·그룹
  참조는 유지됩니다.

구성 명령과 같은 검증기와 서식 직렬화기를 사용하며, 원시 HTML 패치나 암묵적
서식 병합은 받지 않습니다. 검사 및 패치 보고에는 노트 개수도 포함됩니다.
그래프 연산과 마찬가지로 dry run은 후보 문서 전체를 검증하고 실제 출력은 새
파일로 만듭니다. 데스크톱에서 열면 일반 노트처럼 편집하고 이후 편집의 Undo/Redo와
저장·재열기를 사용할 수 있습니다. CLI가 이미 열린 창의 이력에 작업을 넣지는 않습니다.

### 패치 작성을 위한 원자 ID 조회

`.cdxml` 파일은 JSON이 아니라 XML이므로 `json.loads`로 읽지 않습니다.
`inspect-document` 보고서가 입력 바이트 그대로의 `source_sha256`, 고정된 원자
`id`, 양 끝 원자 `a`·`b`로 찾는 결합 목록을 제공합니다:

```bash
chemvas inspect-document drawing.cdxml > inspection.json
python - <<'PY'
import json
from pathlib import Path
report = json.loads(Path("inspection.json").read_text(encoding="utf-8"))
print("source_sha256", report["source_sha256"])
for atom in report["atoms"]:
    print("atom", atom["id"], atom["element"], atom["x"], atom["y"])
for bond in report["bonds"]:
    print("bond", bond["a"], bond["b"], bond["order"], bond["style"])
PY
```

조회 결과와 구성 입력은 같은 원자를 다르게 표기합니다. 한쪽 형태를 다른 쪽에 그대로 복사하지 마세요:

```json
{
  "composition_atom": {"id": 1, "element": "NH3", "x": 92.0, "y": 72.0,
                       "explicit_label": true, "formal_charge": 1},
  "inspection_atom_excerpt": {"id": 1, "element": "NH3", "x": 92.0, "y": 72.0,
                              "color": "#000000", "explicit_label": true,
                              "annotation": {"formal_charge": 1},
                              "attached_mark_kinds": ["plus"]}
}
```

`composition_atom`은 `compose-document` 입력입니다. 평평한 필드이며 전하를 생략하면 0입니다. `inspection_atom_excerpt`는 `inspect-document` 출력의 `atoms` 배열 항목 하나입니다. 전하와 라디칼 값은 `annotation` 안에 중첩되고 키가 없으면 0입니다.

전하도 라디칼도 없는 원자는 조회 결과에서 `"annotation": {}`입니다. 다중도는 `bond["style"]`이 아니라 `bond["order"]`로 읽으세요. 차수 2 결합이 스타일 `single`로 보고될 수 있습니다.

원자 라벨을 변경하는 단일 연산:

```json
{"op":"update_atom", "atom_id":1, "changes":{"element":"O"}}
```

### 말단기 결합 각도 수정

말단 치환기의 결합 방향을 각도로 지정합니다:

```json
{"op":"set_terminal_angle", "pivot_id":6, "reference_id":2,
 "terminal_id":7, "angle_degrees":-120}
```

## 저장된 계산 계획

좌표 없는 단일 분자의 2D 배치에 RDKit을 사용하며 `machine.json`을 쓰지 않습니다.
`.cdxml`에 이미 저장된 계산 계획은 현재 그림과 맞을 때 유지됩니다.
현재 그림을 저장하면 그 계획이 빠지는 경우 저장은 거부됩니다.
반응 매핑 패널과, 계획을 만들거나 내보내는 명령은 없습니다.
그래프 검사는 `inspect-document`입니다.


## 용지 크기

흰 사각형을 그려 용지를 대신하지 말고 composition의 `settings`에 용지 크기를
지정합니다. 기본은 A4 가로이며 A0–A5, Letter, Legal, Tabloid를 지원합니다.

```json
{
  "settings": {"sheet_size": "A3", "sheet_orientation": "landscape"}
}
```

사용자 지정은 각 변 10–3000 mm의 실제 가로·세로를 지정합니다.
`sheet_orientation`은 표준 용지에만 적용됩니다.

```json
{
  "settings": {
    "sheet_size": "Custom",
    "sheet_orientation": "landscape",
    "sheet_custom_size_mm": [600, 400]
  }
}
```

좌표 원점은 용지 중앙이며 1인치는 72 drawing units입니다. 600 × 400 mm 용지는
약 ±850.39 × ±566.93 범위입니다. 라벨과 선 여백을 남기고
`check-layout --sheet-only`로 확인합니다. 크기를 바꿔도 그림 좌표는 유지됩니다.

### 분자 좌표로 반응식 조립

`chemvas assemble-reaction input.cdxml --output assembled.cdxml`은 분자 내부 좌표와
반응 단계의 역할 참조로 단일 단계 반응식을 조립한다. 위치를 지운 화살표, 기존 더하기
기호와 조건 문구를 입력에 포함한다. 출력 CDXML은 `render-document`로 그릴 수 있다.
[설계 기록](adr/0076-assemble-reaction-cli.md)

`--max-width-pt 468`을 지정하면 SVG 출력 폭이 한도를 넘는 반응식만 윤곽을 따라 재배치한다. 각 분자의 내부 좌표와 글자 크기를 보존하며, 기본 축척의 SVG 폭을 검증한 뒤 CDXML을 저장한다.
