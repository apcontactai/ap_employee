"use client";

import type { ReactNode } from "react";

type AppShellProps = {
  children: ReactNode;
  title: string;
  active: "overview" | "invoices";
};

export default function AppShell({
  children,
  title,
  active,
}: AppShellProps) {
  return (
    <div className="app-shell">
      <aside className="sidebar" aria-label="Primary navigation">
        <div className="brand">
          <div className="brand-mark">AI</div>
          <div className="brand-name">AI Employee</div>
        </div>

        <div className="nav-label">Workspace</div>

        <nav className="nav">
          <a
            className={`nav-item ${
              active === "overview" ? "active" : ""
            }`}
            href="/"
          >
            <span className="nav-icon">⌂</span>
            <span>Overview</span>
          </a>

          <a
            className={`nav-item ${
              active === "invoices" ? "active" : ""
            }`}
            href="/invoices"
          >
            <span className="nav-icon">□</span>
            <span>Invoices</span>
          </a>

          <a className="nav-item" href="#">
            <span className="nav-icon">◇</span>
            <span>Vendors</span>
          </a>

          <a className="nav-item" href="#">
            <span className="nav-icon">✓</span>
            <span>Approvals</span>
          </a>
        </nav>

        <div className="sidebar-spacer" />

        <div className="nav">
          <a className="nav-item" href="#">
            <span className="nav-icon">⚙</span>
            <span>Settings</span>
          </a>

          <a className="nav-item" href="#">
            <span className="nav-icon">?</span>
            <span>Help</span>
          </a>
        </div>
      </aside>

      <div className="workspace">
        <header className="topbar">
          <button
            className="mobile-menu"
            aria-label="Open navigation"
          >
            ☰
          </button>

          <div className="topbar-title">
            Accounts Payable / {title}
          </div>

          <div className="topbar-actions">
            <button
              className="icon-button"
              aria-label="Notifications"
            >
              ♧
            </button>

            <div
              className="avatar"
              aria-label="User profile"
            >
              AD
            </div>
          </div>
        </header>

        {children}
      </div>
    </div>
  );
}