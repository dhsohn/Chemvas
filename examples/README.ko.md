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
| `review` | 겹침, 용지 밖 배치, 작은 글자 또는 높이 초과를 확인하세요. 오류가 없으면 종료 코드는 `1`입니다. |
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
