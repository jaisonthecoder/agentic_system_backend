/* global React, Icon */
const { useState, useEffect } = React;

/* ─────────── Wordmark ─────────── */
const Wordmark = ({ size = 22 }) => (
  <div style={{ display: "flex", alignItems: "center", gap: 9 }}>
    <span style={{ position: "relative", width: size, height: size }}>
      <span style={{
        position: "absolute", inset: 0, borderRadius: 4,
        border: "1.5px solid var(--text)",
      }} />
      <span style={{
        position: "absolute", left: "50%", top: "50%",
        width: size * 0.4, height: size * 0.4,
        borderRadius: 999, background: "var(--accent)",
        transform: "translate(-50%, -50%)",
      }} />
    </span>
    <span style={{
      fontFamily: "var(--font-display)", fontSize: size * 0.95,
      letterSpacing: "-0.02em", lineHeight: 1, fontStyle: "italic",
    }}>Atelier</span>
  </div>
);

/* ─────────── Agent mark — small geometric, hue-tinted ─────────── */
const AgentMark = ({ agent, size = 44, ring = true }) => {
  const c = `var(--${agent.hue})`;
  const initials = agent.name.split(" ").map(w => w[0]).slice(0, 2).join("");
  return (
    <div style={{
      width: size, height: size, borderRadius: 10,
      background: "var(--bg-elev-2)",
      boxShadow: ring ? `inset 0 0 0 1px var(--hairline), inset 0 0 0 ${size * 0.05}px ${c}` : "inset 0 0 0 1px var(--hairline)",
      display: "grid", placeItems: "center", flexShrink: 0,
      position: "relative", overflow: "hidden",
    }}>
      <span style={{
        fontFamily: "var(--font-display)", fontStyle: "italic",
        fontSize: size * 0.42, fontWeight: 400, color: c, lineHeight: 1,
        letterSpacing: "-0.04em",
      }}>{initials}</span>
    </div>
  );
};

/* ─────────── Pill ─────────── */
const Pill = ({ children, tone = "neutral", style }) => {
  const tones = {
    neutral: { bg: "transparent", fg: "var(--text-3)", b: "var(--hairline-strong)" },
    accent:  { bg: "var(--accent-soft)", fg: "var(--accent)", b: "transparent" },
    success: { bg: "transparent", fg: "var(--success)", b: "color-mix(in oklab, var(--success) 40%, transparent)" },
    warning: { bg: "transparent", fg: "var(--warning)", b: "color-mix(in oklab, var(--warning) 40%, transparent)" },
    danger:  { bg: "transparent", fg: "var(--danger)",  b: "color-mix(in oklab, var(--danger) 40%, transparent)" },
  };
  const t = tones[tone] || tones.neutral;
  return (
    <span style={{
      display: "inline-flex", alignItems: "center", gap: 5,
      padding: "3px 9px", borderRadius: 999,
      fontSize: 11, fontWeight: 500, letterSpacing: 0.2,
      background: t.bg, color: t.fg,
      border: `1px solid ${t.b}`, whiteSpace: "nowrap",
      ...style,
    }}>{children}</span>
  );
};

/* ─────────── Button — flat, sharp, editorial ─────────── */
const Button = ({ children, variant = "secondary", size = "md", icon, iconRight, fullWidth, onClick, style, type = "button", disabled }) => {
  const variants = {
    primary: { bg: "var(--text)", fg: "var(--bg)", hover: "var(--text-2)", border: "var(--text)" },
    accent:  { bg: "var(--accent)", fg: "var(--text-on-accent)", hover: "color-mix(in oklab, var(--accent) 88%, #000)", border: "var(--accent)" },
    secondary:{ bg: "transparent", fg: "var(--text)", hover: "var(--bg-tint)", border: "var(--hairline-strong)" },
    ghost:   { bg: "transparent", fg: "var(--text-2)", hover: "var(--bg-tint)", border: "transparent" },
    danger:  { bg: "var(--danger)", fg: "#fff", hover: "color-mix(in oklab, var(--danger) 88%, #000)", border: "var(--danger)" },
  };
  const sizes = {
    sm: { p: "5px 12px", f: 12.5, h: 28 },
    md: { p: "8px 16px", f: 13.5, h: 36 },
    lg: { p: "11px 22px", f: 14.5, h: 44 },
  };
  const v = variants[variant] || variants.secondary;
  const sz = sizes[size] || sizes.md;
  const [hover, setHover] = useState(false);
  return (
    <button
      type={type} onClick={onClick} disabled={disabled}
      onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}
      style={{
        display: "inline-flex", alignItems: "center", justifyContent: "center", gap: 6,
        height: sz.h, padding: sz.p, borderRadius: 6,
        fontSize: sz.f, fontWeight: 500, letterSpacing: -0.005,
        background: hover && !disabled ? v.hover : v.bg,
        color: v.fg, border: `1px solid ${v.border}`,
        transition: "background 0.15s, color 0.15s, transform 0.1s",
        opacity: disabled ? 0.5 : 1, cursor: disabled ? "not-allowed" : "pointer",
        width: fullWidth ? "100%" : "auto",
        ...style,
      }}>
      {icon && <Icon name={icon} size={sz.f + 1} strokeWidth={1.7} />}
      {children}
      {iconRight && <Icon name={iconRight} size={sz.f + 1} strokeWidth={1.7} />}
    </button>
  );
};

/* ─────────── Tabs — underline ─────────── */
const Tabs = ({ items, value, onChange }) => (
  <div style={{ display: "inline-flex", gap: 22, position: "relative", boxShadow: "inset 0 -1px 0 var(--hairline)" }}>
    {items.map(it => {
      const active = it.id === value;
      return (
        <button key={it.id} onClick={() => onChange(it.id)}
          style={{
            padding: "10px 0",
            fontSize: 13.5, fontWeight: active ? 600 : 500,
            color: active ? "var(--text)" : "var(--text-3)",
            position: "relative",
            transition: "color 0.15s",
          }}>
          {it.label}
          {active && (
            <span style={{
              position: "absolute", left: 0, right: 0, bottom: -1, height: 1.5,
              background: "var(--text)",
            }} />
          )}
        </button>
      );
    })}
  </div>
);

/* ─────────── Search ─────────── */
const SearchField = ({ value, onChange, placeholder = "Search" }) => (
  <div style={{
    display: "flex", alignItems: "center", gap: 10,
    padding: "10px 14px", borderRadius: 999,
    background: "var(--bg-elev-2)",
    border: "1px solid var(--hairline)",
    color: "var(--text-3)", width: "100%",
  }}>
    <Icon name="search" size={15} strokeWidth={1.7} />
    <input
      value={value} onChange={e => onChange?.(e.target.value)}
      placeholder={placeholder}
      style={{
        flex: 1, background: "transparent", border: "none", outline: "none",
        color: "var(--text)", fontSize: 13.5, fontWeight: 400,
      }}
    />
    {value && (
      <button onClick={() => onChange?.("")} style={{ color: "var(--text-3)", display: "grid", placeItems: "center" }}>
        <Icon name="close" size={13} strokeWidth={1.8} />
      </button>
    )}
  </div>
);

/* ─────────── Sidebar ─────────── */
const Sidebar = ({ tab, setTab, installedCount }) => {
  const items = [
    { id: "marketplace", label: "Index" },
    { id: "search",      label: "Search" },
    { id: "categories",  label: "Disciplines" },
    { id: "skills",      label: "Skill Library" },
    { id: "installed",   label: "My Workshop", badge: installedCount },
  ];
  return (
    <aside style={{
      borderRight: "1px solid var(--hairline)",
      padding: "26px 22px", position: "sticky", top: 0, height: "100vh",
      display: "flex", flexDirection: "column", gap: 6,
    }}>
      <div style={{ marginBottom: 28 }}>
        <Wordmark />
      </div>
      <div className="eyebrow" style={{ marginBottom: 8, padding: "0 4px" }}>Browse</div>
      {items.map((it, i) => {
        const active = it.id === tab;
        return (
          <button key={it.id} onClick={() => setTab(it.id)}
            style={{
              display: "flex", alignItems: "center", gap: 10,
              padding: "8px 4px", textAlign: "left",
              fontSize: 14, fontWeight: 400,
              color: active ? "var(--text)" : "var(--text-3)",
              transition: "color 0.15s",
              position: "relative",
            }}>
            <span style={{
              fontFamily: "var(--font-display)", fontStyle: "italic", fontSize: 12,
              color: active ? "var(--accent)" : "var(--text-4)",
              minWidth: 16,
            }}>{String(i + 1).padStart(2, "0")}</span>
            <span style={{ flex: 1 }}>{it.label}</span>
            {it.badge != null && it.badge > 0 && (
              <span style={{
                fontSize: 11, fontWeight: 500,
                color: active ? "var(--text-2)" : "var(--text-4)",
                fontFamily: "var(--font-mono)",
              }}>{String(it.badge).padStart(2, "0")}</span>
            )}
            {active && (
              <span style={{
                position: "absolute", left: -22, top: "50%", width: 2, height: 14,
                background: "var(--accent)", transform: "translateY(-50%)",
              }} />
            )}
          </button>
        );
      })}
      <div style={{ flex: 1 }} />
      <div className="eyebrow" style={{ marginBottom: 6, padding: "0 4px" }}>Build</div>
      <button style={{
        textAlign: "left", padding: "10px 4px",
        fontFamily: "var(--font-display)", fontSize: 18, fontStyle: "italic",
        letterSpacing: "-0.01em", lineHeight: 1.1,
        color: "var(--text)",
      }}>
        Compose your<br />own agent →
      </button>
      <div style={{ fontSize: 12, color: "var(--text-3)", padding: "0 4px", marginTop: 4 }}>
        Stitch skills, attach connectors, ship in minutes.
      </div>
    </aside>
  );
};

/* ─────────── Top bar ─────────── */
const TopBar = ({ kicker, title, lede, theme, toggleTheme, right }) => (
  <header style={{
    position: "sticky", top: 0, zIndex: 30,
    backdropFilter: "var(--nav-blur)", WebkitBackdropFilter: "var(--nav-blur)",
    background: "var(--nav-bg)",
    boxShadow: "inset 0 -1px 0 var(--hairline)",
  }}>
    <div style={{
      maxWidth: 1280, margin: "0 auto", padding: "18px 36px 22px",
      display: "flex", alignItems: "flex-end", gap: 24,
    }}>
      <div style={{ flex: 1, minWidth: 0 }}>
        {kicker && <div className="eyebrow" style={{ marginBottom: 8 }}>{kicker}</div>}
        <div className="display" style={{ fontSize: "clamp(36px, 5vw, 56px)", lineHeight: 1, color: "var(--text)" }}>{title}</div>
        {lede && <div style={{ fontSize: 14, color: "var(--text-3)", marginTop: 10, maxWidth: 520, lineHeight: 1.5 }}>{lede}</div>}
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        {right}
        <button onClick={toggleTheme} title="Toggle theme" style={{
          width: 36, height: 36, borderRadius: 999,
          border: "1px solid var(--hairline-strong)", color: "var(--text-2)",
          display: "grid", placeItems: "center",
        }}>
          <Icon name={theme === "dark" ? "sun" : "moon"} size={16} strokeWidth={1.7} />
        </button>
      </div>
    </div>
  </header>
);

Object.assign(window, { Wordmark, AgentMark, Pill, Button, Tabs, SearchField, Sidebar, TopBar });
