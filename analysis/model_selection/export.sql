-- 모델 비교용 평가 표. Supabase SQL 편집기에서 실행하고 결과를 CSV 로 내려받는다(읽기 전용).
-- 편집기의 행 수 제한(기본값이 있다)을 끄고 실행한다. 잘리면 뒤쪽 날짜가 빠진다.
-- 열은 app.evaluation 의 백테스트 CSV 와 이름이 같다. 차량번호는 내보내지 않지만 trip_key 에
-- 차량 ID 가 있으므로 결과 파일은 data/backtest/ 에 두고 커밋하지 않는다.
-- 규칙 버전은 backend/app/core/rules.py 와 같아야 한다(테스트가 확인한다).
SELECT
    ef.trip_key,
    ef.service_date,
    ef.route_id,
    r.route_name,
    ef.lead_time_min,
    to_char(ef.issued_at AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD"T"HH24:MI:SS') || '+09:00' AS reference_at,
    cf.seats,
    cf.headway_min,
    ef.status,
    cf.uncomputable_reason,
    ef.n,
    ef.k,
    ef.label,
    ef.label_grade,
    ef.rules_version,
    ef.label_rule_version
FROM public.eval_forecast ef
JOIN public.route r ON r.route_id = ef.route_id
JOIN public.case_feature cf
  ON cf.trip_key = ef.trip_key
 AND cf.station_id = ef.station_id
 AND cf.lead_time_min = ef.lead_time_min
 AND cf.rule_version = 'case-feature-v1'
LEFT JOIN public.service_day sd ON sd.service_date = ef.service_date
WHERE ef.station_id = '235000392'  -- 덕현초교 잠실행
  AND ef.rules_version = '2026-10-06.1'
  AND ef.label_rule_version = 'f06-v1'
  AND ef.label IS NOT NULL
  AND COALESCE(sd.is_holiday, false) = false
  AND COALESCE(sd.operation_kind, 'regular') = 'regular'
ORDER BY ef.service_date, ef.trip_key, ef.lead_time_min;
