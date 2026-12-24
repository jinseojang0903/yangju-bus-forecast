import { Link, NavLink, Outlet } from "react-router";
import { CollectionStatusBar } from "../features/health/components/CollectionStatusBar";
import { cx } from "../lib/classNames";
import styles from "./AppLayout.module.css";

export function AppLayout() {
  return (
    <div className={styles.shell}>
      <header className={styles.header}>
        <div className={styles.headerInner}>
          <div className={styles.brandBlock}>
            <Link to="/" className={styles.brand}>
              <span className={styles.busIcon} aria-hidden="true">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="none" aria-hidden="true">
                  <rect x="4" y="4" width="16" height="13" rx="3" fill="currentColor" />
                  <rect x="6.5" y="6.5" width="11" height="5" rx="1" fill="#ffffff" />
                  <circle cx="8" cy="19.5" r="1.5" fill="currentColor" />
                  <circle cx="16" cy="19.5" r="1.5" fill="currentColor" />
                </svg>
              </span>
              <span>탈 수 있을까?</span>
            </Link>
            <div className={styles.subRow}>
              <p className={styles.tagline}>양주 광역버스 무좌석 위험 예보</p>
              <span className={styles.awardPill}>양주시 AI 공모전 최우수상</span>
            </div>
          </div>

          <nav className={styles.nav} aria-label="주요 메뉴">
            <NavLink
              to="/"
              end
              className={({ isActive }) => cx(styles.navLink, isActive && styles.navLinkActive)}
            >
              예보
            </NavLink>
            <NavLink
              to="/report"
              className={({ isActive }) => cx(styles.navLink, isActive && styles.navLinkActive)}
            >
              리포트
            </NavLink>
          </nav>
        </div>
      </header>

      <div className={styles.statusBand}>
        <div className={styles.statusInner}>
          <CollectionStatusBar />
        </div>
      </div>

      <main className={styles.main}>
        <Outlet />
      </main>

      <footer className={styles.footer}>
        <div className={styles.footerInner}>
          <p className={styles.opsLine}>
            <span className={styles.opsDot} aria-hidden="true" />
            <span>
              AWS EC2 수집기(평일 자동 가동) · Supabase PostgreSQL 17 · Vercel 실시간 연동
            </span>
          </p>
          <div className={styles.footerLinks}>
            <a
              href="https://github.com/jinseojang0903/yangju-bus-forecast"
              target="_blank"
              rel="noreferrer"
              className={styles.footerLink}
            >
              GitHub
            </a>
            <span aria-hidden="true">·</span>
            <a href="/docs" target="_blank" rel="noreferrer" className={styles.footerLink}>
              API 문서
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}
