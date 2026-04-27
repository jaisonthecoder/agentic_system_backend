/* global React, Icon, AgentMark, Pill, Button, AGENTS_BY_ID, CATEGORY_BY_ID */
const { useState: useStateAC } = React;

/* ─────────── AgentRow — editorial index row ─────────── */
const AgentRow = ({ agent, onOpen, installed }) => {
  const [hover, setHover] = useStateAC(false);
  const cat = CATEGORY_BY_ID[agent.category];
  const c = `var(--${agent.hue})`;
  return (
    <button onClick={() => onOpen?.(agent.id)}
      onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}
      style={{
        display: "grid", gridTemplateColumns: "60px 1fr auto", gap: 24, alignItems: "center",
        textAlign: "left", padding: "22px 8px", width: "100%",
        boxShadow: "inset 0 -1px 0 var(--hairline)",
        background: hover ? "var(--bg-tint)" : "transparent",
        transition: "background 0.18s",
      }}>
      <span className="numeral" style={{ fontSize: 26, color: hover ? c : "var(--text-4)", transition: "color 0.18s" }}>
        {agent.index}
      </span>
      <div style={{ minWidth: 0, display: "flex", flexDirection: "column", gap: 4 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span className="display" style={{ fontSize: 22, color: "var(--text)", letterSpacing: "-0.015em" }}>{agent.name}</span>
          <span style={{ fontSize: 11, color: c, fontWeight: 500, letterSpacing: 0.6, textTransform: "uppercase" }}>· {cat.label}</span>
          {agent.editor && <Pill tone="accent">Editor's pick</Pill>}
          {installed && <Pill tone="success">Installed</Pill>}
        </div>
        <div style={{ fontSize: 14, color: "var(--text-2)", lineHeight: 1.45 }}>{agent.tagline}</div>
        <div style={{ display: "flex", gap: 18, fontSize: 12, color: "var(--text-3)", marginTop: 4, fontFamily: "var(--font-mono)" }}>
          <span>{agent.type}</span>
          <span>★ {agent.rating}</span>
          <span>{agent.installs} installs</span>
          <span>{agent.runtime}</span>
        </div>
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
        <span style={{ fontSize: 14, fontWeight: 500, color: agent.price === "Free" ? "var(--success)" : "var(--text)" }}>{agent.price}</span>
        <Icon name="arrowRight" size={18} color={hover ? c : "var(--text-3)"} strokeWidth={1.5} style={{ transition: "color 0.18s, transform 0.18s", transform: hover ? "translateX(2px)" : "none" }} />
      </div>
    </button>
  );
};

/* ─────────── AgentCard — small card for grids ─────────── */
const AgentCard = ({ agent, onOpen, installed, compact }) => {
  const [hover, setHover] = useStateAC(false);
  const c = `var(--${agent.hue})`;
  return (
    <button onClick={() => onOpen?.(agent.id)}
      onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}
      style={{
        textAlign: "left", display: "flex", flexDirection: "column", gap: 14,
        padding: compact ? 18 : 22, borderRadius: 10,
        background: "var(--bg-elev)",
        border: "1px solid var(--hairline)",
        boxShadow: hover ? "var(--shadow-md)" : "var(--shadow-sm)",
        transform: hover ? "translateY(-2px)" : "none",
        transition: "all 0.2s var(--ease-spring)",
        width: "100%", height: "100%", position: "relative", overflow: "hidden",
      }}>
      {/* Top accent bar */}
      <span style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: 3, background: c }} />
      <div style={{ display: "flex", alignItems: "flex-start", gap: 12 }}>
        <AgentMark agent={agent} size={42} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <div className="numeral" style={{ fontSize: 13, color: "var(--text-4)" }}>{agent.index}</div>
          <div className="display" style={{ fontSize: 22, lineHeight: 1.05, marginTop: 2, color: "var(--text)" }}>{agent.name}</div>
        </div>
        {installed && <Pill tone="success">In use</Pill>}
      </div>
      <div style={{ fontSize: 13.5, color: "var(--text-2)", lineHeight: 1.5, flex: 1 }}>{agent.tagline}</div>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, marginTop: "auto", paddingTop: 10, boxShadow: "inset 0 1px 0 var(--hairline)" }}>
        <span style={{ fontSize: 11.5, color: "var(--text-3)", fontFamily: "var(--font-mono)", letterSpacing: 0.4 }}>
          {agent.type} · ★ {agent.rating}
        </span>
        <span style={{ fontSize: 13, fontWeight: 500, color: agent.price === "Free" ? "var(--success)" : "var(--text)" }}>{agent.price}</span>
      </div>
    </button>
  );
};

/* ─────────── Hero — magazine cover ─────────── */
const HeroFeature = ({ agent, onOpen }) => {
  const c = `var(--${agent.hue})`;
  return (
    <div style={{
      position: "relative", padding: "44px 0 56px",
      borderTop: "1px solid var(--hairline)",
      borderBottom: "1px solid var(--hairline)",
      marginBottom: 56,
    }}>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 64, alignItems: "center" }} className="hero-cols">
        <div>
          <div className="eyebrow" style={{ color: c, marginBottom: 14 }}>Volume Ⅸ — Editor's letter</div>
          <h1 className="display" style={{ fontSize: "clamp(48px, 6.5vw, 84px)", lineHeight: 0.95, letterSpacing: "-0.03em", color: "var(--text)" }}>
            {agent.tagline.replace(/\.$/, "")}<span style={{ color: c }}>.</span>
          </h1>
          <p style={{ fontSize: 16, color: "var(--text-2)", lineHeight: 1.55, marginTop: 22, maxWidth: 480 }}>
            {agent.description}
          </p>
          <div style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 28 }}>
            <Button variant="primary" size="lg" iconRight="arrowRight" onClick={() => onOpen(agent.id)}>
              Read & install — {agent.price}
            </Button>
            <span style={{ fontSize: 12.5, color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>
              ★ {agent.rating} · {agent.installs} installs
            </span>
          </div>
        </div>
        <div style={{ position: "relative", aspectRatio: "4 / 5", borderRadius: 4, overflow: "hidden", border: "1px solid var(--hairline)", background: "var(--bg-elev-2)" }}>
          {/* Editorial "plate" — geometric composition, not a photo */}
          <Plate agent={agent} />
          <div style={{
            position: "absolute", left: 18, bottom: 18, right: 18,
            display: "flex", alignItems: "flex-end", justifyContent: "space-between", gap: 12,
          }}>
            <div>
              <div className="numeral" style={{ fontSize: 18, color: "var(--text-3)" }}>Plate №{agent.index}</div>
              <div className="display" style={{ fontSize: 28, color: "var(--text)", marginTop: 2 }}>{agent.name}</div>
            </div>
            <div style={{ fontSize: 11, color: "var(--text-3)", fontFamily: "var(--font-mono)", letterSpacing: 0.4, textAlign: "right" }}>
              by {agent.creator.name}<br/>{agent.model}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

/* ─────────── Plate — geometric composition based on the agent's hue ─────────── */
const Plate = ({ agent }) => {
  const c = `var(--${agent.hue})`;
  // Pick a layout based on agent index modulo
  const variant = parseInt(agent.index, 10) % 4;
  return (
    <div style={{ position: "absolute", inset: 0, padding: 18 }}>
      <svg viewBox="0 0 200 250" width="100%" height="100%" style={{ display: "block" }}>
        {/* Frame */}
        <rect x="2" y="2" width="196" height="246" fill="none" stroke="currentColor" strokeOpacity="0.12" strokeWidth="0.5" />
        {variant === 0 && <>
          <circle cx="100" cy="115" r="62" fill={c} opacity="0.14" />
          <circle cx="100" cy="115" r="62" fill="none" stroke={c} strokeWidth="0.6" />
          <circle cx="100" cy="115" r="34" fill="none" stroke={c} strokeWidth="0.6" />
          <line x1="20"  y1="115" x2="180" y2="115" stroke={c} strokeWidth="0.4" strokeDasharray="2 4" />
          <line x1="100" y1="35"  x2="100" y2="195" stroke={c} strokeWidth="0.4" strokeDasharray="2 4" />
        </>}
        {variant === 1 && <>
          <rect x="40" y="55" width="120" height="120" fill={c} opacity="0.10" />
          <rect x="40" y="55" width="120" height="120" fill="none" stroke={c} strokeWidth="0.6" />
          <rect x="62" y="77" width="76" height="76"  fill="none" stroke={c} strokeWidth="0.6" />
          <line x1="40" y1="115" x2="160" y2="115" stroke={c} strokeWidth="0.4" />
          <line x1="100" y1="55" x2="100" y2="175" stroke={c} strokeWidth="0.4" />
        </>}
        {variant === 2 && <>
          {[0,1,2,3,4,5].map(i => <line key={i} x1={30 + i*28} y1="40" x2={30 + i*28} y2="200" stroke={c} strokeWidth="0.5" opacity={0.2 + i*0.12} />)}
          <circle cx="100" cy="120" r="46" fill="var(--bg-elev-2)" />
          <circle cx="100" cy="120" r="46" fill="none" stroke={c} strokeWidth="0.7" />
          <text x="100" y="128" textAnchor="middle" fontFamily="var(--font-display)" fontSize="48" fontStyle="italic" fill={c}>{agent.name[0]}</text>
        </>}
        {variant === 3 && <>
          <polygon points="100,30 170,180 30,180" fill={c} opacity="0.10" stroke={c} strokeWidth="0.6" />
          <polygon points="100,70 145,170 55,170" fill="none" stroke={c} strokeWidth="0.6" />
          <line x1="100" y1="30" x2="100" y2="210" stroke={c} strokeWidth="0.4" strokeDasharray="2 4" />
        </>}
        {/* Tick marks */}
        {[0,1,2,3,4].map(i => (
          <g key={i} style={{ color: "var(--text-4)" }}>
            <line x1={20 + i*40} y1="225" x2={20 + i*40} y2="232" stroke="currentColor" strokeWidth="0.4" />
            <text x={20 + i*40} y="240" textAnchor="middle" fontFamily="var(--font-mono)" fontSize="5" fill="currentColor">{(i*25).toString().padStart(3,"0")}</text>
          </g>
        ))}
      </svg>
    </div>
  );
};

/* ─────────── Sheet ─────────── */
const Sheet = ({ open, onClose, children, width = 720 }) => {
  if (!open) return null;
  return (
    <div onClick={onClose}
      style={{
        position: "fixed", inset: 0, zIndex: 60,
        background: "color-mix(in oklab, var(--bg) 60%, #000 40%)", backdropFilter: "blur(6px)",
        animation: "fadeIn 0.2s var(--ease-out)",
        display: "grid", placeItems: "center", padding: 20,
      }}>
      <div onClick={e => e.stopPropagation()}
        style={{
          background: "var(--bg-elev)", borderRadius: 10,
          width: "100%", maxWidth: width, maxHeight: "92vh", overflow: "hidden",
          boxShadow: "var(--shadow-lg)", animation: "sheetIn 0.32s var(--ease-spring)",
          display: "flex", flexDirection: "column",
          border: "1px solid var(--hairline)",
        }}>
        {children}
      </div>
    </div>
  );
};

/* ─────────── Agent detail ─────────── */
const AgentDetail = ({ agentId, onClose, onInstall, installed }) => {
  const agent = AGENTS_BY_ID[agentId];
  if (!agent) return null;
  const cat = CATEGORY_BY_ID[agent.category];
  const c = `var(--${agent.hue})`;
  return (
    <Sheet open={!!agentId} onClose={onClose} width={780}>
      {/* Header strip */}
      <div style={{
        padding: "28px 36px 22px", boxShadow: "inset 0 -1px 0 var(--hairline)",
        display: "grid", gridTemplateColumns: "auto 1fr auto", gap: 20, alignItems: "flex-start",
      }}>
        <span className="numeral" style={{ fontSize: 36, color: c, lineHeight: 1 }}>{agent.index}</span>
        <div style={{ minWidth: 0 }}>
          <div className="eyebrow" style={{ color: c, marginBottom: 6 }}>{cat.label} — {agent.type}</div>
          <div className="display" style={{ fontSize: 36, lineHeight: 1, letterSpacing: "-0.02em" }}>{agent.name}</div>
          <div style={{ fontSize: 14, color: "var(--text-3)", marginTop: 8 }}>
            by <span style={{ color: "var(--text)" }}>{agent.creator.name}</span> · ★ {agent.rating} ({agent.reviews} reviews) · {agent.installs} installs
          </div>
        </div>
        <button onClick={onClose} style={{ width: 30, height: 30, borderRadius: 999, border: "1px solid var(--hairline-strong)", color: "var(--text-2)", display: "grid", placeItems: "center" }}>
          <Icon name="close" size={14} strokeWidth={1.8} />
        </button>
      </div>
      {/* Body */}
      <div style={{ padding: "26px 36px 30px", overflowY: "auto", flex: 1 }}>
        <div style={{ display: "grid", gridTemplateColumns: "1.4fr 1fr", gap: 36 }} className="detail-cols">
          <div>
            <div className="eyebrow" style={{ marginBottom: 10 }}>About</div>
            <p style={{ fontSize: 15.5, color: "var(--text-2)", lineHeight: 1.6, marginBottom: 28 }}>{agent.description}</p>

            <div className="eyebrow" style={{ marginBottom: 10 }}>Skills used</div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 28 }}>
              {agent.tools.map(t => (
                <span key={t} style={{ fontFamily: "var(--font-mono)", fontSize: 12, padding: "4px 10px", borderRadius: 999, border: "1px solid var(--hairline-strong)", color: "var(--text-2)" }}>{t}</span>
              ))}
            </div>

            <div className="eyebrow" style={{ marginBottom: 10 }}>Permissions</div>
            <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
              {agent.permissions.map((p, i) => (
                <li key={p} style={{ display: "flex", alignItems: "center", gap: 10, padding: "10px 0", boxShadow: i === agent.permissions.length - 1 ? "none" : "inset 0 -1px 0 var(--hairline)" }}>
                  <Icon name="lock" size={14} color="var(--text-3)" strokeWidth={1.6} />
                  <span style={{ fontSize: 13.5, color: "var(--text-2)" }}>{p}</span>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <div style={{ aspectRatio: "4 / 5", borderRadius: 4, border: "1px solid var(--hairline)", background: "var(--bg-elev-2)", position: "relative", marginBottom: 18 }}>
              <Plate agent={agent} />
            </div>
            <div style={{ borderTop: "1px solid var(--hairline)", paddingTop: 14, display: "flex", flexDirection: "column", gap: 10 }}>
              <FactRow k="Runtime" v={agent.runtime} />
              <FactRow k="Model" v={agent.model} />
              <FactRow k="Pricing" v={agent.price} />
              <FactRow k="Discipline" v={cat.label} />
            </div>
          </div>
        </div>
      </div>
      {/* Footer */}
      <div style={{ padding: "16px 36px", boxShadow: "inset 0 1px 0 var(--hairline)", display: "flex", gap: 10, alignItems: "center" }}>
        <Button variant="ghost" size="md" icon="bookmark">Save for later</Button>
        <div style={{ flex: 1 }} />
        {installed
          ? <Button variant="secondary" size="md" icon="check">Already in your workshop</Button>
          : <Button variant="primary" size="md" iconRight="arrowRight" onClick={() => onInstall(agent.id)}>Install — {agent.price}</Button>}
      </div>
    </Sheet>
  );
};

const FactRow = ({ k, v }) => (
  <div style={{ display: "flex", justifyContent: "space-between", gap: 12, fontSize: 13 }}>
    <span style={{ color: "var(--text-3)" }}>{k}</span>
    <span style={{ color: "var(--text)", fontFamily: "var(--font-mono)" }}>{v}</span>
  </div>
);

Object.assign(window, { AgentRow, AgentCard, HeroFeature, Plate, Sheet, AgentDetail });
