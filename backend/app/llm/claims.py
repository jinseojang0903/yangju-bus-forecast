"""설명 문장의 주장이 스냅샷과 맞는지 검사한다(출력 검사 ② values_match).

숫자가 스냅샷 어딘가에 있는지만 보면 'G1300 20%, 1306 75%'처럼 노선끼리 바뀐 값이 통과한다.
그래서 문장을 노선별 구간으로 나누고, 구간의 모든 주장을 만족하는 차량이 있을 때만 통과시킨다.

- 해석하지 못한 숫자나 허용 어휘(_WORD_STEMS)에 없는 낱말이 하나라도 있으면 실패다. 틀린 표현을
  하나씩 금지하기만 하면 새 표현이 나올 때마다 뚫리기 때문이다. 막혀도 고정 문구가 나갈 뿐이다.
- 허용한 낱말로도 뜻이 바뀌는 어순('좌석 확률이 75%')은 _MISATTRIBUTED_VALUE_RE 로 따로 막는다.
- 숫자 없는 주장(위험의 높고 낮음, 추천, 마감 안 도착)도 그 노선의 계산 결과와 맞춰 본다.
- 허용한 낱말끼리 엮은 틀린 문장까지 모두 잡지는 못한다. 새 낱말을 허용할 때는 그 낱말이 버스에
  대한 새 주장을 만들 수 있는지 먼저 본다.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Literal

from app.core.gbis_catalog import KST
from app.schemas.common import ForecastStatus, RiskLevel
from app.schemas.snapshot import Bus, SnapshotResponse

TimeRole = Literal[
    "deadline", "snapshot", "forecast", "at_station", "at_destination", "none", "any"
]

# --- 숫자 표현 -----------------------------------------------------------------
_CLOCK_RE = re.compile(
    r"(?:(오전|오후)\s*)?(?<!\d)(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\d:])"
    r"|(?:(오전|오후)\s*)?(?<!\d)(\d{1,2})\s*시(?![간대])(?:\s*(\d{1,2})\s*분|\s*(반))?"
)
_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|퍼센트|프로)")
_CASES_RE = re.compile(
    r"(\d+)\s*(?:회|번|건)\s*(?:의\s*)?(?:운행\s*)?(?:중|가운데)\s*(?:에\s*)?(\d+)\s*(?:회|번|건)"
)
_CASE_COUNT_RE = re.compile(r"(\d+)\s*(?:회|번|건)")
# 건수가 '0석이었던 횟수'로 쓰였는지. '0석 위험'처럼 예보 이름을 꾸미는 말은 뺀다.
_ZERO_SEAT = r"(?:(?<!\d)0석|만석|만차|무좌석)"
_ZERO_COUNT_AFTER_RE = re.compile(
    r"[가-힣]{0,3}\s*(?:(?:운행|사례)[가-힣]*\s*)?(?:도착[가-힣]*\s*)?(?:때\s*|시\s*)?"
    + _ZERO_SEAT
    + r"(?!\s*(?:위험|확률|가능성|비율))"
)
_ZERO_COUNT_BEFORE_RE = re.compile(
    _ZERO_SEAT + r"[가-힣]*\s*(?:(?:운행|사례|경우|횟수)[가-힣]*)?\s*$"
)
# 예보의 선행시간. '마감 15분 전 도착'이나 '5분 전에 도착했어요'는 선행시간이 아니다.
_LEAD_RE = re.compile(r"(\d+)\s*분\s*전(?=\s*(?:시점의?\s*)?예보)")
_MINUTES_LEFT_RE = re.compile(
    r"(\d+)\s*분\s*(?:정도|쯤|가량)?\s*(?:뒤|후|이내|안에|내에|남[가-힣]*)"
    r"|도착까지\s*(?:약\s*)?(\d+)\s*분"
)
_HEADWAY_RE = re.compile(
    r"간격[이은]?\s*(?:약\s*)?(\d+(?:\.\d+)?)\s*분|(\d+(?:\.\d+)?)\s*분\s*간격"
)
_SEATS_RE = re.compile(
    r"(\d+)\s*(?:석|자리|좌석|개\s*(?:좌석|자리))|(?:자리|좌석)[가이는은]?\s*(\d+)\s*개"
)
_CURRENT_SEATS_BEFORE_RE = re.compile(r"(?:지금|현재|잔여|남은)[^.,]{0,8}$")
_CURRENT_SEATS_AFTER_RE = re.compile(r"\s*(?:[이가은는만]|정도)?\s*(?:남|뿐|밖에)")
# '0석 위험', '18회가 0석'은 예보의 이름이다. 이런 말이 없는 '0석'은 지금 좌석으로 본다.
_ZERO_SEAT_CONCEPT_RE = re.compile(r"위험|확률|가능성|비율|사례|회|번|건|%")
_FULL_RE = re.compile(r"만차|만석|무좌석")
_FULL_NOW_RE = re.compile(r"(?:만차|만석|무좌석)\s*(?:이에요|예요|입니다|이며|이고|상태)")
# 한글로 쓴 수는 값을 맞춰 볼 수 없으므로 통과시키지 않는다.
_HANGUL_NUMBER_RE = re.compile(
    r"(?<![가-힣])[영공일이삼사오육칠팔구십백천]+"
    r"\s*(?:퍼센트|프로|석|건|회(?!차)|번|분(?!석)|대(?![가-힣]))"
    r"|(?<![가-힣])(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|열한|열두)"
    r"\s*(?:시(?![간각점])|석|건|번|회|분|대(?![가-힣]))"
)
_TOO_LONG_NUMBER_RE = re.compile(r"\d{7,}")


# --- 숫자 없는 주장 ------------------------------------------------------------
# 낱말 뒤의 어미까지 함께 잡아, 허용 어휘를 검사할 때 이미 해석한 부분으로 지운다.
def _claim(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?:{pattern})[가-힣]*")


_HIGH_RE = _claim(
    r"높|위험(?:해|합|하)|(?:위험|가능성|확률)[이은도]?\s*(?:커|크|큰)|붐비|붐빌|혼잡"
)
_LOW_RE = _claim(r"낮|(?:위험|가능성|확률)[이은도]?\s*(?:작|적)|여유|넉넉|한산|수월|안전")
_MEDIUM_RE = _claim(r"보통|중간")
_COMPARISON_RE = re.compile(r"(?<![가-힣])더(?![가-힣])|보다|훨씬|가장|제일|상대적|비해|대비")
_EARLIER_RE = _claim(r"먼저|빨리|일찍|빠르|빠른")
_LATER_RE = _claim(r"늦게|나중에")
_RECOMMEND_RE = _claim(
    r"추천|권해|권장|대안|낫|나은|나아|유리|선택|고르|기다리|기다려"
    r"|좋(?:아|은|습|을|겠)|(?<![가-힣])타(?:세|시|는|면|도|보|\s*보)|탑승|이용"
    r"|갈아\s*타|바꿔\s*타"
)
_MEETS_DEADLINE_RE = _claim(
    r"마감\s*(?:시각|시간)?\s*(?:안(?:에|이|으|입|인)|전|이전|내에)|늦지\s*않|제때|제시간"
    r"|까지[^.]{0,15}도착|마감[^.]{0,14}(?:지[키킬켜]|맞[추출춰])"
)
_MISSES_DEADLINE_RE = _claim(r"마감[^.]{0,8}(?:넘|지나|초과|늦|놓)|지각")
_NO_ALTERNATIVE_RE = _claim(
    r"(?:마감[가-힣\s]{0,8}안에\s*(?:도착하는\s*|도착할\s*수\s*있는\s*)?)?"
    r"(?:버스|차|노선|후보|대안)[가이는은도]?\s*없"
)
_NO_PROBABILITY_RE = _claim(
    r"확률[을이은]?\s*없"
    r"|확률[을은]?\s*(?:아직\s*)?(?:제공|계산|내|알)(?:하|되)?지\s*(?:않|못)"
)
_TOO_FEW_CASES_RE = _claim(r"(?:사례|근거|기록|자료|데이터)[가이는은도]?\s*부족")
_OUTSIDE_HOURS_RE = _claim(r"(?:예보|수집|운영)\s*시간[이은]?\s*(?:아니|아닌)")
_CLAIM_RES = (
    _NO_ALTERNATIVE_RE,
    _NO_PROBABILITY_RE,
    _TOO_FEW_CASES_RE,
    _OUTSIDE_HOURS_RE,
    _MISSES_DEADLINE_RE,
    _MEETS_DEADLINE_RE,
    _HIGH_RE,
    _LOW_RE,
    _MEDIUM_RE,
    _EARLIER_RE,
    _LATER_RE,
    _RECOMMEND_RE,
)
# 부정문은 뜻이 뒤집혀 낱말만으로 판단할 수 없다. 뜻을 따로 확인하는 아래 표현만 예외다.
_CHECKED_NEGATION_RES = (
    _NO_ALTERNATIVE_RE,
    _NO_PROBABILITY_RE,
    _OUTSIDE_HOURS_RE,
    re.compile(r"늦지\s*않"),
)
_NO_SEAT_RISK_RE = re.compile(
    r"(?<!무)(?:빈\s*)?(?:자리|좌석)[이가]?\s*없을\s*(?=위험|확률|가능성)"
)
# '자리가 있어요'는 지금 좌석인지 도착 때 좌석인지 가를 수 없다. 좌석은 'N석'으로만 말하게 한다.
_VAGUE_SEATS_RE = re.compile(
    r"(?<![무\d개])(?<!개\s)(?:자리|좌석|잔여석)[가이는은도]?"
    r"\s*(?:있|남|충분|많|없|부족|적|넉넉|여유)"
)
_NEGATION_RE = re.compile(r"않|못|아니|아닌|아닐|없|말(?:고|아)|(?<![가-힣])안(?![가-힣])")
# 확률·사례 수가 '도착 때 0석'이 아닌 다른 일의 값인 것처럼 읽히는 문장.
_MISATTRIBUTED_VALUE_RE = re.compile(
    r"(?:있|남|여유|넉넉|낮을|높을)[가-힣]*\s*(?:확률|가능성|비율)"
    r"|(?<!0석으로\s)(?<!0석\s상태로\s)(?<!만차로\s)도착할\s*(?:확률|가능성|비율)"
    r"|\d\s*(?:회|번|건)[가-힣]{0,3}\s*(?:마감|도착했|여유|좌석|자리|잔여|빈)"
    # '20% 확률로 여유 있어요': 0석 확률을 자리가 있을 확률로 뒤집은 말이다.
    r"|(?:확률|가능성)으?로(?![^,.]{0,8}(?:0석|만석|만차|무좌석))"
    r"[^,.]{0,10}(?:있|남|여유|넉넉|자리|좌석)"
    r"|\d\s*(?:%|퍼센트|프로)로?\s*(?:좌석|자리|잔여|빈)"
    r"|(?<!무)(?:좌석|잔여석|자리)[이가의]?\s*(?:확률|가능성|비율)"
    r"|(?<!무)(?:좌석|잔여석|자리)[이가은는]?\s*\d+(?:\.\d+)?\s*(?:%|퍼센트|프로)"
    # '1306의 위험은 G1300의 75%보다 높다'는 어느 노선의 값과 견주는지 가를 수 없다.
    r"|\d\s*(?:%|퍼센트|프로|회|번|건|석|분)\s*보다"
    # 마감은 이용자가 정한 도착 시각이다. '곧 마감', '운행이 마감'은 다른 뜻이 된다.
    r"|곧\s*마감|운행[이은]?\s*마감|마감[됐됩되된]|의\s*대안"
)

# --- 허용 어휘 -----------------------------------------------------------------
_WORD_STEMS = (
    # 버스·장소
    "버스", "차량", "노선", "광역", "직행", "정류장", "정류소", "목적지", "앞차", "간격", "역",
    # 좌석·예보
    "잔여석", "잔여", "좌석", "빈자리", "자리", "무좌석", "만차", "만석", "확률", "가능성",
    "위험도", "위험", "등급", "수준", "상태", "예보", "예비", "예상", "예정", "비율", "사례",
    "기록", "근거", "과거", "운행", "횟수", "정보", "데이터", "수치", "계산", "결과",
    # 시각
    "지금", "현재", "오늘", "내일", "다음", "시각", "시간", "마감", "기준", "당시", "정도", "이내",
    "수집", "갱신", "시작", "운영", "도착",
    # 비교·이음말
    "보다", "훨씬", "더", "가장", "제일", "상대적", "비해", "비교", "대비", "대신", "따라서",
    "그래서", "하지만", "반면", "그리고", "또한", "다만", "그중", "가운데", "따르면",
    # 풀이말·안내
    "있", "남", "보여", "보이", "나타", "안내", "참고", "확인", "제공", "표시", "화면", "함께",
    "주세", "옵니", "와요", "오는", "오고", "오지",
)  # fmt: skip
_SINGLE_WORDS = (
    "차", "편", "곧", "약", "총", "때", "시", "중", "전", "후", "뒤", "수", "것", "값", "또",
    "석", "회", "번",
)  # fmt: skip
# '비슷한'은 과거 사례를 꾸밀 때만 허용한다. '1306도 비슷한 수준'은 확인할 수 없는 주장이다.
_SIMILAR_CASES_RE = re.compile(r"(?:비슷한|유사한?)\s*(?:조건의\s*)?(?=과거|운행|사례|기록)")
# 조사와 어미에 쓰는 글자. 뜻이 있는 낱말이 되지 않게 어간 뒤나 홀로 짧게 올 때만 허용한다.
_ENDING = (
    "[은는이가을를의에서로으와과도만까지부터보다하한할합함해했여였었어아았습요고며면든던데"
    "인일임라입예된될되돼됐됩려게기났나냅낸니쯤뿐]"
)
_ALLOWED_WORD_RE = re.compile(
    rf"(?:(?:{'|'.join(_WORD_STEMS)}){_ENDING}{{0,6}}"
    rf"|(?:{'|'.join(_SINGLE_WORDS)}){_ENDING}{{0,4}}"
    rf"|안(?:에|이|으|입|인){_ENDING}{{0,4}}"
    rf"|{_ENDING}{{1,5}})"
)

# --- 노선 ----------------------------------------------------------------------
_VEHICLE_WORD = r"\s*(?:번)?\s*(?:버스|노선|차량|차)?\s*"
_BACKGROUND_AFTER_ROUTE_RE = re.compile(_VEHICLE_WORD + r"(?:보다|대신|에\s*비해|대비)")
_ROUTE_JOINER_RE = re.compile(_VEHICLE_WORD + r"(?:과|와|이랑|랑|하고|및|,|·|/|이나|나|또는)\s*")
_BOTH_VEHICLES_RE = re.compile(r"두\s*(?:버스|노선|차량|차)(?:\s*모두)?")
# 다음 노선 앞의 꾸미는 말은 여기서 끊어 그 노선에 붙인다('…높고, 추천 버스는 1306').
_CLAUSE_END_RE = re.compile(r",\s*|(?:고|며|지만|니|는데|은데|라서|아서|어서|여서)\s+")
_NOT_NEXT_FORECAST_RE = re.compile(r"다음(?!\s*예보)")

# '도착' 같은 말이 시각에 걸린다고 보는 거리(글자 수).
_ROLE_WINDOW_AFTER = 16
_ROLE_WINDOW_BEFORE = 12
_ROLE_RE = re.compile(
    r"(?P<deadline>마감|까지)|(?P<snapshot>기준|현재|시점|수집|갱신)|(?P<forecast>예보|시작|재개)"
    r"|(?P<at_station>도착|와요|옵니다|오는|오고)|(?P<none>출발)"
)
_DEADLINE_BEFORE_RE = re.compile(r"마감\s*(?:시각|시간)?\s*(?:인|은)?\s*$")
_SENTENCE_END_RE = re.compile(r"(?<!\d)\.+|\.+(?!\d)|[!?。]+|\n+")


@dataclass(frozen=True)
class _Forecast:
    probability: float | None
    risk_level: RiskLevel | None
    n: int | None = None
    k: int | None = None
    issued_at: datetime | None = None
    seats: int | None = None
    headway_min: float | None = None
    status: ForecastStatus | None = None


_NO_FORECAST = _Forecast(None, None)


@dataclass(frozen=True)
class _Vehicle:
    """설명이 말할 수 있는 차량 하나의 사실(buses 와 alternatives.candidates 를 합친 것)."""

    route_name: str
    station_arrival_at: datetime | None
    destination_arrival_at: datetime | None
    minutes_to_arrival: int | None
    current_seats: int | None
    seats_updated_at: datetime | None
    meets_deadline: bool | None
    is_recommended: bool
    selected: _Forecast  # 화면에 보이는 예보
    by_lead_time: dict[int, _Forecast] = field(default_factory=dict)


@dataclass(frozen=True)
class _Clock:
    hour: int
    minute: int
    second: int | None
    role: TimeRole

    def matches(self, moment: datetime) -> bool:
        local = moment.astimezone(KST)
        return (local.hour, local.minute) == (self.hour, self.minute) and (
            self.second is None or local.second == self.second
        )


@dataclass(frozen=True)
class _Claims:
    clocks: tuple[_Clock, ...]
    percents: tuple[str, ...]
    case_pairs: tuple[tuple[int, int], ...]
    case_counts: tuple[tuple[int, bool], ...]  # (건수, 0석이었던 횟수라고 말했는가)
    lead_times: frozenset[int]
    minutes_left: tuple[int, ...]
    headways: tuple[float, ...]
    seats: tuple[tuple[int, bool], ...]  # (석, 지금 잔여석이라고 말했는가)
    words: str  # 숫자를 지운 나머지 문장


@dataclass(frozen=True)
class _Segment:
    text: str  # 노선 이름을 지운 구간
    routes: tuple[str, ...]  # 구간의 주어 노선. 비어 있으면 어느 버스인지 말하지 않았다
    compared_routes: tuple[str, ...]  # 'G1300보다'처럼 비교 대상으로만 나온 노선


def normalize_explanation(text: str, snapshot: SnapshotResponse) -> str:
    """전각 문자·보이지 않는 문자를 정리하고, 정류장 이름 안의 마침표를 문장 끝과 구분한다."""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")
    normalized = re.sub(r"[^\S\n]+", " ", normalized)
    for name in (snapshot.station.name, snapshot.destination.name):
        normalized = normalized.replace(name, _place_name(name))
    return normalized.strip()


def split_sentences(normalized_text: str) -> list[str]:
    """normalize_explanation 을 거친 글을 문장으로 나눈다. 소수점은 문장 끝으로 보지 않는다."""
    return [part.strip() for part in _SENTENCE_END_RE.split(normalized_text) if part.strip()]


def are_claims_supported(normalized_text: str, snapshot: SnapshotResponse) -> bool:
    """글의 모든 낱말을 해석할 수 있고, 모든 주장이 스냅샷으로 뒷받침되면 True."""
    normalized_text = _NO_SEAT_RISK_RE.sub("0석 ", normalized_text)
    if (
        not normalized_text.replace("\n", " ").isprintable()  # 짝 없는 서로게이트 등
        or _TOO_LONG_NUMBER_RE.search(normalized_text)
        or _VAGUE_SEATS_RE.search(normalized_text)
        or _HANGUL_NUMBER_RE.search(normalized_text)
        or _MISATTRIBUTED_VALUE_RE.search(normalized_text)
        or _NOT_NEXT_FORECAST_RE.search(normalized_text)
        or _has_unchecked_negation(normalized_text)
        or not _is_service_state_supported(normalized_text, snapshot)
    ):
        return False

    vehicles = _collect_vehicles(snapshot)
    route_names = tuple(dict.fromkeys(vehicle.route_name for vehicle in vehicles))
    # 같은 노선이 두 대면 글 전체가 한 차량의 값이어야 한다. 구간마다 남은 차량만 이어 간다.
    remaining = {name: [v for v in vehicles if v.route_name == name] for name in route_names}
    # 노선이 하나뿐이면 이름을 말하지 않아도 어느 버스인지 분명하다.
    subject: tuple[str, ...] = route_names if len(route_names) == 1 else ()
    for sentence in split_sentences(normalized_text):
        for segment in _split_by_route(sentence, route_names, subject):
            if not _is_segment_supported(segment, vehicles, remaining, snapshot):
                return False
            subject = segment.routes or subject
    return True


def _has_unchecked_negation(text: str) -> bool:
    for pattern in _CHECKED_NEGATION_RES:
        text = pattern.sub(" ", text)
    return bool(_NEGATION_RE.search(text))


def _is_service_state_supported(text: str, snapshot: SnapshotResponse) -> bool:
    if _OUTSIDE_HOURS_RE.search(text) and snapshot.service.state == "in_service":
        return False
    if "내일" not in text:
        return True
    next_start = snapshot.service.next_forecast_start_at
    today = snapshot.computed_at.astimezone(KST).date()
    return next_start is not None and next_start.astimezone(KST).date() == today + timedelta(days=1)


# ---------------------------------------------------------------------------
# 스냅샷에서 차량별 사실 모으기
# ---------------------------------------------------------------------------
def _place_name(name: str) -> str:
    return name.replace(".", "·")


def _forecasts_of(bus: Bus) -> dict[int, _Forecast]:
    return {
        int(forecast.lead_time_min): _Forecast(
            probability=forecast.no_seat_probability,
            risk_level=forecast.risk_level,
            n=forecast.n,
            k=forecast.k,
            issued_at=forecast.issued_at,
            seats=forecast.inputs.seats,
            headway_min=forecast.inputs.headway_min,
            status=forecast.status,
        )
        for forecast in bus.forecasts
    }


def _collect_vehicles(snapshot: SnapshotResponse) -> list[_Vehicle]:
    recommended = snapshot.alternatives.recommended
    recommended_key = (recommended.route_id, recommended.vehicle_id) if recommended else None
    candidates = {(c.route_id, c.vehicle_id, c.source): c for c in snapshot.alternatives.candidates}

    vehicles: list[_Vehicle] = []
    for bus in snapshot.buses:
        candidate = candidates.pop((bus.route_id, bus.vehicle_id, bus.source), None)
        by_lead_time = _forecasts_of(bus)
        selected = by_lead_time.get(bus.selected_lead_time_min or 0, _NO_FORECAST)
        vehicles.append(
            _Vehicle(
                route_name=bus.route_name,
                station_arrival_at=bus.station_arrival_at,
                destination_arrival_at=candidate.destination_arrival_at if candidate else None,
                minutes_to_arrival=bus.minutes_to_arrival,
                current_seats=bus.current_seats,
                seats_updated_at=bus.seats_updated_at,
                meets_deadline=candidate.meets_deadline if candidate else None,
                is_recommended=(bus.route_id, bus.vehicle_id) == recommended_key,
                selected=selected,
                by_lead_time=by_lead_time,
            )
        )
    # 시간표상 다음 차처럼 buses 에 없는 후보
    for candidate in candidates.values():
        vehicles.append(
            _Vehicle(
                route_name=candidate.route_name,
                station_arrival_at=candidate.station_arrival_at,
                destination_arrival_at=candidate.destination_arrival_at,
                minutes_to_arrival=None,
                current_seats=None,
                seats_updated_at=None,
                meets_deadline=candidate.meets_deadline,
                is_recommended=(candidate.route_id, candidate.vehicle_id) == recommended_key,
                selected=_Forecast(candidate.no_seat_probability, candidate.risk_level),
            )
        )
    return vehicles


# ---------------------------------------------------------------------------
# 허용 어휘
# ---------------------------------------------------------------------------
def _are_words_known(words: str, snapshot: SnapshotResponse) -> bool:
    """이미 해석한 주장과 스냅샷의 장소 이름을 지운 뒤, 남은 낱말이 모두 허용 어휘인지 본다."""
    station = _place_name(snapshot.station.name)
    names = {
        station,
        *station.split("·"),
        snapshot.station.direction_label,
        _place_name(snapshot.destination.name),
    }
    rest = _SIMILAR_CASES_RE.sub(" ", words)
    for name in sorted(names, key=len, reverse=True):
        rest = re.sub(rf"(?<![가-힣]){re.escape(name)}", " ", rest)
    for pattern in _CLAIM_RES:
        rest = pattern.sub(" ", rest)
    letters = "".join(ch if ch.isalpha() else " " for ch in rest)
    return all(_ALLOWED_WORD_RE.fullmatch(word) for word in letters.split())


# ---------------------------------------------------------------------------
# 문장 → 노선별 구간
# ---------------------------------------------------------------------------
def _split_by_route(
    sentence: str, route_names: Sequence[str], subject: tuple[str, ...]
) -> list[_Segment]:
    """문장을 노선별 구간으로 나눈다. 첫 노선 앞의 꾸미는 말은 그 첫 노선에 붙인다.

    노선이 없는 문장은 앞 문장의 노선(subject)을 이어받는다.
    """
    if not route_names:
        return [_Segment(sentence, (), ())]
    names = "|".join(re.escape(name) for name in sorted(route_names, key=len, reverse=True))
    mentions = list(re.finditer(rf"(?<![A-Za-z0-9-])(?:{names})(?![A-Za-z0-9-])", sentence))
    masked = sentence
    for mention in mentions:
        blank = " " * len(mention.group(0))
        masked = masked[: mention.start()] + blank + masked[mention.end() :]

    compared = [m for m in mentions if _BACKGROUND_AFTER_ROUTE_RE.match(sentence, m.end())]
    compared_routes = tuple(m.group(0) for m in compared)
    groups: list[list[re.Match[str]]] = []
    for mention in mentions:
        if mention in compared:
            continue
        if groups and _ROUTE_JOINER_RE.fullmatch(sentence, groups[-1][-1].end(), mention.start()):
            groups[-1].append(mention)
        else:
            groups.append([mention])

    if not groups:
        if len(route_names) == 2 and _BOTH_VEHICLES_RE.search(masked):
            both = _BOTH_VEHICLES_RE.sub(" ", masked)
            return [_Segment(both, tuple(route_names), compared_routes)]
        return [_Segment(masked, subject, compared_routes)]

    segments: list[_Segment] = []
    starts = [0]
    # '두 버스 모두 마감 안에 도착하지만 1306이 …'의 앞 절은 두 노선 모두의 이야기다.
    first_start = groups[0][0].start()
    if len(route_names) == 2 and _BOTH_VEHICLES_RE.search(masked, 0, first_start):
        clause_ends = list(_CLAUSE_END_RE.finditer(masked, 0, first_start))
        if clause_ends:
            starts = [clause_ends[-1].end()]
            both = _BOTH_VEHICLES_RE.sub(" ", masked[: starts[0]])
            segments.append(_Segment(both, tuple(route_names), ()))
    for previous, group in pairwise(groups):
        gap_start, gap_end = previous[-1].end(), group[0].start()
        clause_ends = list(_CLAUSE_END_RE.finditer(masked, gap_start, gap_end))
        starts.append(clause_ends[-1].end() if clause_ends else gap_end)
    starts.append(len(sentence))
    return segments + [
        _Segment(
            masked[starts[index] : starts[index + 1]],
            tuple(dict.fromkeys(m.group(0) for m in group)),
            compared_routes,
        )
        for index, group in enumerate(groups)
    ]


# ---------------------------------------------------------------------------
# 구간 → 주장
# ---------------------------------------------------------------------------
def _time_role(segment: str, start: int, end: int, snapshot: SnapshotResponse) -> TimeRole:
    """시각이 무엇의 시각인지. 바로 뒤의 말을 먼저 보고, 없으면 앞의 말을 본다."""
    after = re.split(r"\d", segment[end : end + _ROLE_WINDOW_AFTER])[0]
    before = re.split(r"\d", segment[max(0, start - _ROLE_WINDOW_BEFORE) : start])[-1]
    if _DEADLINE_BEFORE_RE.search(before):  # '마감 08:30 안에 도착'의 시각은 도착이 아니라 마감이다
        return "deadline"
    keyword = _ROLE_RE.search(after)
    context = before + (after[: keyword.end()] if keyword else after)
    if keyword is None:
        keyword = next(reversed(list(_ROLE_RE.finditer(before))), None)
    if keyword is None or keyword.lastgroup is None:
        return "any"
    if keyword.lastgroup != "at_station":
        return keyword.lastgroup  # type: ignore[return-value]
    # 목적지를 말하지 않은 '도착'은 내 정류장 도착이다.
    return "at_destination" if _is_destination_mentioned(context, snapshot) else "at_station"


def _is_destination_mentioned(text: str, snapshot: SnapshotResponse) -> bool:
    # '잠실행'은 목적지 도착이 아니라 방향이다.
    text = text.replace(snapshot.station.direction_label, "")
    return _place_name(snapshot.destination.name) in text or "목적지" in text


def _parse_clock(match: re.Match[str], role: TimeRole) -> _Clock | None:
    half_day = match.group(1) or match.group(5)
    hour = int(match.group(2) or match.group(6))
    if match.group(2) is not None:
        minute = int(match.group(3))
    else:
        minute = 30 if match.group(8) else int(match.group(7) or 0)
    second = int(match.group(4)) if match.group(4) else None
    if half_day is not None and not 1 <= hour <= 12:
        # '오전 08:21'은 자연스럽지만 '오후 20시'는 표기가 어긋난 것으로 본다.
        return None
    if half_day == "오후" and hour < 12:
        hour += 12
    elif half_day == "오전" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    return _Clock(hour, minute, second, role)


def _extract_claims(segment: str, snapshot: SnapshotResponse) -> _Claims | None:
    """구간의 주장을 뽑는다. 해석하지 못한 숫자가 남으면 None."""
    rest = segment

    def take(pattern: re.Pattern[str], filler: str = " ") -> list[re.Match[str]]:
        nonlocal rest
        found = list(pattern.finditer(rest))
        for match in found:
            blank = filler * (match.end() - match.start())
            rest = rest[: match.start()] + blank + rest[match.end() :]
        return found

    clocks: list[_Clock] = []
    for match in take(_CLOCK_RE):
        role = _time_role(segment, match.start(), match.end(), snapshot)
        clock = _parse_clock(match, role)
        if clock is None:
            return None
        clocks.append(clock)

    percents = tuple(_format_number(float(m.group(1))) for m in take(_PERCENT_RE))
    case_pairs = tuple((int(m.group(1)), int(m.group(2))) for m in take(_CASES_RE))
    case_counts = tuple(
        (
            int(m.group(1)),
            bool(
                _ZERO_COUNT_AFTER_RE.match(segment, m.end())
                or _ZERO_COUNT_BEFORE_RE.search(segment[: m.start()])
            ),
        )
        for m in take(_CASE_COUNT_RE)
    )
    headways = tuple(float(m.group(1) or m.group(2)) for m in take(_HEADWAY_RE))
    lead_times = frozenset(int(m.group(1)) for m in take(_LEAD_RE))
    minutes_left: list[int] = []
    for match in take(_MINUTES_LEFT_RE):
        # 남은 시간은 지금부터 내 정류장까지뿐이다. '10분 뒤 잠실에 도착', '마감 10분 뒤'는
        # 맞춰 볼 값이 없다.
        after = re.split(r"[\d,]", segment[match.end() : match.end() + _ROLE_WINDOW_AFTER])[0]
        is_after_deadline = bool(_DEADLINE_BEFORE_RE.search(segment[: match.start()]))
        if is_after_deadline or _is_destination_mentioned(after, snapshot):
            return None
        minutes_left.append(int(match.group(1) or match.group(2)))
    seats: list[tuple[int, bool]] = []
    # 빈칸으로 지우면 '좌석이 3석 남아'가 '좌석이 남아'(여유 있다는 주장)로 읽힌다.
    for match in take(_SEATS_RE, filler="#"):
        count = int(match.group(1) or match.group(2))
        is_current = bool(
            _CURRENT_SEATS_BEFORE_RE.search(segment[: match.start()])
            or _CURRENT_SEATS_AFTER_RE.match(segment, match.end())
        )
        if count == 0 and not is_current:
            if _ZERO_SEAT_CONCEPT_RE.search(segment):
                continue
            is_current = True
        seats.append((count, is_current or not (lead_times or "예보" in segment)))
    is_forecast_term = bool(_ZERO_SEAT_CONCEPT_RE.search(segment))
    if _FULL_NOW_RE.search(rest) or (_FULL_RE.search(rest) and not is_forecast_term):
        seats.append((0, True))

    if any(ch.isdigit() for ch in rest):
        return None
    return _Claims(
        clocks=tuple(clocks),
        percents=percents,
        case_pairs=case_pairs,
        case_counts=case_counts,
        lead_times=lead_times,
        minutes_left=tuple(minutes_left),
        headways=headways,
        seats=tuple(seats),
        words=rest,
    )


# ---------------------------------------------------------------------------
# 주장 ↔ 사실
# ---------------------------------------------------------------------------
def _is_segment_supported(
    segment: _Segment,
    vehicles: Sequence[_Vehicle],
    remaining: dict[str, list[_Vehicle]],
    snapshot: SnapshotResponse,
) -> bool:
    """구간의 주장을 모두 만족하는 차량이 노선마다 있으면 True. remaining 을 그 차량들로 좁힌다."""
    claims = _extract_claims(segment.text, snapshot)
    if claims is None or not _are_words_known(claims.words, snapshot):
        return False
    if _NO_ALTERNATIVE_RE.search(claims.words):
        if snapshot.alternatives.status != "no_alternative":
            return False
        claims = replace(claims, words=_NO_ALTERNATIVE_RE.sub(" ", claims.words))
    if not segment.routes:
        return _is_supported_without_vehicle(claims, vehicles, snapshot)

    compared = [
        v
        for v in vehicles
        if v.route_name in segment.compared_routes and v.route_name not in segment.routes
    ]
    for route in segment.routes:
        remaining[route] = [
            vehicle
            for vehicle in remaining[route]
            if _is_supported_by(
                claims,
                vehicle,
                compared or [v for v in vehicles if v is not vehicle],
                snapshot,
            )
        ]
        if not remaining[route]:
            return False
    return True


def _is_supported_without_vehicle(
    claims: _Claims, vehicles: Sequence[_Vehicle], snapshot: SnapshotResponse
) -> bool:
    """어느 버스인지 말하지 않은 문장은 버스에 대한 주장을 담을 수 없다."""
    has_number = (
        claims.percents
        or claims.case_pairs
        or claims.case_counts
        or claims.lead_times
        or claims.minutes_left
        or claims.headways
        or claims.seats
    )
    vehicle_claims = (
        _HIGH_RE,
        _LOW_RE,
        _MEDIUM_RE,
        _EARLIER_RE,
        _LATER_RE,
        _RECOMMEND_RE,
        _MEETS_DEADLINE_RE,
        _MISSES_DEADLINE_RE,
    )
    if has_number or any(pattern.search(claims.words) for pattern in vehicle_claims):
        return False
    if _NO_PROBABILITY_RE.search(claims.words) and any(
        vehicle.selected.probability is not None for vehicle in vehicles
    ):
        return False
    if _TOO_FEW_CASES_RE.search(claims.words) and not (
        vehicles and all(v.selected.status == "insufficient_cases" for v in vehicles)
    ):
        return False
    return _are_clocks_supported(claims.clocks, None, _NO_FORECAST, snapshot)


def _is_supported_by(
    claims: _Claims, vehicle: _Vehicle, others: Sequence[_Vehicle], snapshot: SnapshotResponse
) -> bool:
    forecast = vehicle.selected
    if claims.lead_times:
        if len(claims.lead_times) > 1:
            return False
        named = vehicle.by_lead_time.get(next(iter(claims.lead_times)))
        if named is None:
            return False
        forecast = named
    if snapshot.stale and any(is_current for _, is_current in claims.seats):
        return False  # 오래된 잔여석을 지금 값처럼 말하지 않는다
    return (
        _are_numbers_supported(claims, vehicle, forecast)
        and _are_clocks_supported(claims.clocks, vehicle, forecast, snapshot)
        and _are_risk_words_supported(claims.words, forecast, others)
        and _are_choice_words_supported(claims.words, vehicle)
        and _is_arrival_order_supported(claims.words, vehicle, others, snapshot)
    )


def _format_number(value: float) -> str:
    return f"{value:.1f}".removesuffix(".0")


def _are_numbers_supported(claims: _Claims, vehicle: _Vehicle, forecast: _Forecast) -> bool:
    allowed_percents: set[str] = set()
    if forecast.probability is not None:
        percent = forecast.probability * 100
        allowed_percents = {f"{percent:.0f}", _format_number(percent)}
    allowed_seats = {vehicle.current_seats, forecast.seats}
    return (
        all(percent in allowed_percents for percent in claims.percents)
        and all(pair == (forecast.n, forecast.k) for pair in claims.case_pairs)
        and all(
            count == (forecast.k if is_zero_seat else forecast.n)
            for count, is_zero_seat in claims.case_counts
        )
        and all(minutes == vehicle.minutes_to_arrival for minutes in claims.minutes_left)
        and all(headway == forecast.headway_min for headway in claims.headways)
        and all(
            count == vehicle.current_seats if is_current else count in allowed_seats
            for count, is_current in claims.seats
        )
    )


def _are_clocks_supported(
    clocks: Iterable[_Clock],
    vehicle: _Vehicle | None,
    forecast: _Forecast,
    snapshot: SnapshotResponse,
) -> bool:
    station = vehicle.station_arrival_at if vehicle else None
    destination = vehicle.destination_arrival_at if vehicle else None
    snapshot_times = (
        snapshot.computed_at,
        snapshot.data_updated_at,
        vehicle.seats_updated_at if vehicle else None,
    )
    forecast_times = (forecast.issued_at, snapshot.service.next_forecast_start_at)
    moments: dict[TimeRole, tuple[datetime | None, ...]] = {
        "deadline": (),
        "none": (),
        "snapshot": snapshot_times,
        "forecast": forecast_times,
        "at_station": (station,),
        "at_destination": (destination,),
        "any": (*snapshot_times, *forecast_times, station, destination),
    }

    def is_supported(clock: _Clock) -> bool:
        is_deadline = (
            clock.role in ("deadline", "any")
            and clock.second is None
            and snapshot.deadline == f"{clock.hour:02d}:{clock.minute:02d}"
        )
        return is_deadline or any(
            moment is not None and clock.matches(moment) for moment in moments[clock.role]
        )

    return all(is_supported(clock) for clock in clocks)


def _are_risk_words_supported(words: str, forecast: _Forecast, others: Sequence[_Vehicle]) -> bool:
    if _NO_PROBABILITY_RE.search(words) and forecast.probability is not None:
        return False
    if _TOO_FEW_CASES_RE.search(words) and forecast.status != "insufficient_cases":
        return False
    if _MEDIUM_RE.search(words) and forecast.risk_level != "medium":
        return False

    is_high = bool(_HIGH_RE.search(words))
    is_low = bool(_LOW_RE.search(words))
    if not is_high and not is_low:
        return True
    if is_high and is_low:  # '여유로울 가능성이 높다'처럼 방향을 정할 수 없다
        return False
    if not _COMPARISON_RE.search(words):
        return forecast.risk_level == ("high" if is_high else "low")

    # '더·가장'은 등급이 아니라 다른 버스와의 순서를 말한다.
    if forecast.probability is None or not others:
        return False
    for other in others:
        probability = other.selected.probability
        if probability is None:
            return False
        if is_high and forecast.probability <= probability:
            return False
        if is_low and forecast.probability >= probability:
            return False
    return True


def _are_choice_words_supported(words: str, vehicle: _Vehicle) -> bool:
    if _RECOMMEND_RE.search(words) and not vehicle.is_recommended:
        return False
    if _MISSES_DEADLINE_RE.search(words):
        return vehicle.meets_deadline is False
    return not _MEETS_DEADLINE_RE.search(words) or vehicle.meets_deadline is True


def _is_arrival_order_supported(
    words: str, vehicle: _Vehicle, others: Sequence[_Vehicle], snapshot: SnapshotResponse
) -> bool:
    is_earlier = bool(_EARLIER_RE.search(words))
    if not is_earlier and not _LATER_RE.search(words):
        return True
    is_at_destination = _is_destination_mentioned(words, snapshot)

    def arrival_of(target: _Vehicle) -> datetime | None:
        return target.destination_arrival_at if is_at_destination else target.station_arrival_at

    arrival = arrival_of(vehicle)
    if arrival is None or not others:
        return False
    for other in others:
        other_arrival = arrival_of(other)
        if other_arrival is None or arrival == other_arrival:
            return False
        if (arrival < other_arrival) != is_earlier:
            return False
    return True
