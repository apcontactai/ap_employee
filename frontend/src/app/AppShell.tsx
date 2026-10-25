"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { userInitials } from "../lib/auth-state";
import { useAuth } from "./AuthProvider";

type AppShellProps = {
  children: ReactNode;
  title: string;
  active: "overview" | "invoices" | "intake";
};

export default function AppShell({ children, title, active }: AppShellProps) {
  const { self, organization, message, logout } = useAuth();
  const displayName = self?.display_name?.trim() || "Signed-in user";
  const organizationName =
    organization?.kind === "selected"
      ? organization.membership.organization_name
      : "";

  return (
    <div className="app-shell">
      <aside className="sidebar" aria-label="Primary navigation">
        <div className="brand">
          <div className="brand-mark">AI</div>
          <div className="brand-name">AI Employee</div>
        </div>

        <div className="nav-label">Workspace</div>

        <nav className="nav">
          <Link className={`nav-item ${active === "overview" ? "active" : ""}`} href="/">
            <span className="nav-icon" aria-hidden="true">⌂</span>
            <span>Overview</span>
          </Link>

          <Link className={`nav-item ${active === "invoices" ? "active" : ""}`} href="/invoices">
            <span className="nav-icon" aria-hidden="true">□</span>
            <span>Invoices</span>
          </Link>

          <Link className={`nav-item ${active === "intake" ? "active" : ""}`} href="/intake">
            <span className="nav-icon" aria-hidden="true">⇩</span>
            <span>Document security</span>
          </Link>

          <a className="nav-item" href="#">
            <span className="nav-icon" aria-hidden="true">◇</span>
            <span>Vendors</span>
          </a>

          <a className="nav-item" href="#">
            <span className="nav-icon" aria-hidden="true">✓</span>
            <span>Approvals</span>
          </a>
        </nav>

        <div className="sidebar-spacer" />

        <div className="nav">
          <a className="nav-item" href="#">
            <span className="nav-icon" aria-hidden="true">⚙</span>
            <span>Settings</span>
          </a>

          <a className="nav-item" href="#">
            <span className="nav-icon" aria-hidden="true">?</span>
            <span>Help</span>
          </a>
        </div>
      </aside>

      <div className="workspace">
        <header className="topbar">
          <button className="mobile-menu" aria-label="Open navigation">
            ☰
          </button>

          <div className="topbar-title">Accounts Payable / {title}</div>

          <div className="topbar-actions">
            <div className="signed-in-user">
              <div className="signed-in-copy">
                <strong>{displayName}</strong>
                <span>{organizationName}</span>
              </div>

              <div className="avatar" aria-label={`Signed in as ${displayName}`}>
                {userInitials(self?.display_name ?? null)}
              </div>
            </div>

            <button
              className="logout-button"
              type="button"
              onClick={() => void logout()}
            >
              Sign out
            </button>
          </div>
        </header>

        {message && (
          <div className="shell-message" role="alert">
            {message}
          </div>
        )}

        {children}
      </div>
    </div>
  );
}
