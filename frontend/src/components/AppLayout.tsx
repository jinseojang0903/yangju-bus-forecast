import { Link, NavLink, Outlet } from "react-router";
import { CollectionStatusBar } from "../features/health/components/CollectionStatusBar";
import { cx } from "../lib/classNames";
import styles from "./AppLayout.module.css";

export function AppLayout() {
  return (
    <div className={styles.shell}>
      <header className={styles.header}>
        <div className={styles.brandRow}>
          <Link to="/" className={styles.brand}>
            탈 수 있을까?
          </Link>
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
        <p className={styles.tagline}>양주 광역버스 무좌석 위험 예보</p>
      </header>
      <CollectionStatusBar />
      <main className={styles.main}>
        <Outlet />
      </main>
    </div>
  );
}
