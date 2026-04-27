/* global React, Icon, Button, Pill, AgentMark, AgentRow, AgentCard, HeroFeature, SearchField, Tabs, AGENTS, AGENTS_BY_ID, CATEGORIES, CATEGORY_BY_ID, COLLECTIONS, SKILLS, SKILL_GROUPS, INSTALLED, Plate */
const { useState: useStateV, useMemo: useMemoV } = React;

/* ─────────── Discover ─────────── */
const DiscoverView = ({ onOpen }) => {
  const featured = AGENTS_BY_ID["code-reviewer"];
  return (
    <div style={{ maxWidth: 1280, margin: "0 auto", padding: "0 36px 64px" }}>
      <HeroFeature agent={featured} onOpen={onOpen} />

      {COLLECTIONS.map((col, i) => (
        <section key={col.id} style={{ marginBottom: 56 }}>
          <div style={{ display: "flex", alignItems: "flex-end", gap: 14, marginBottom: 22, paddingBottom: 12, boxShadow: "inset 0 -1px 0 var(--hairline)" }}>
            <span className="numeral" style={{ fontSize: 28, color: "var(--text-4)" }}>{`§${(i+1).toString().padStart(2,"0")}`}</span>
            <div style={{ flex: 1 }}>
              <h2 className="display" style={{ fontSize: 32, lineHeight: 1.05, letterSpacing: "-0.02em" }}>{col.title}</h2>
              <p style={{ fontSize: 13.5, color: "var(--text-3)", marginTop: 4 }}>{col.subtitle}</p>
            </div>
            <button style={{ fontSize: 13, color: "var(--text-2)" }}>See all →</button>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: 14 }}>
            {col.agents.map(id => <AgentCard key={id} agent={AGENTS_BY_ID[id]} onOpen={onOpen} compact installed={INSTALLED.includes(id)} />)}
          </div>
        </section>
      ))}

      {/* Index of all */}
      <section>
        <div style={{ display: "flex", alignItems: "flex-end", gap: 14, marginBottom: 12, paddingBottom: 12, boxShadow: "inset 0 -1px 0 var(--hairline)" }}>
          <span className="numeral" style={{ fontSize: 28, color: "var(--text-4)" }}>§04</span>
          <div style={{ flex: 1 }}>
            <h2 className="display" style={{ fontSize: 32, lineHeight: 1.05 }}>Full index</h2>
            <p style={{ fontSize: 13.5, color: "var(--text-3)", marginTop: 4 }}>{AGENTS.length} agents in this volume.</p>
          </div>
        </div>
        <div>
          {AGENTS.map(a => <AgentRow key={a.id} agent={a} onOpen={onOpen} installed={INSTALLED.includes(a.id)} />)}
        </div>
      </section>
    </div>
  );
};

/* ─────────── Search ─────────── */
const SearchView = ({ onOpen }) => {
  const [q, setQ] = useStateV("");
  const [cat, setCat] = useStateV("all");
  const [type, setType] = useStateV("all");
  const [price, setPrice] = useStateV("all");

  const filtered = useMemoV(() => {
    let xs = AGENTS;
    if (cat !== "all") xs = xs.filter(a => a.category === cat);
    if (type !== "all") xs = xs.filter(a => a.type === type);
    if (price === "free") xs = xs.filter(a => a.price === "Free");
    if (price === "paid") xs = xs.filter(a => a.price !== "Free");
    if (q) { const s = q.toLowerCase(); xs = xs.filter(a => a.name.toLowerCase().includes(s) || a.tagline.toLowerCase().includes(s)); }
    return xs;
  }, [q, cat, type, price]);

  return (
    <div style={{ maxWidth: 1280, margin: "0 auto", padding: "0 36px 64px" }}>
      <div style={{ display: "grid", gridTemplateColumns: "200px 1fr", gap: 36 }} className="search-grid">
        <aside style={{ position: "sticky", top: 200, alignSelf: "flex-start", display: "flex", flexDirection: "column", gap: 24 }} className="filter-rail">
          <div><div className="eyebrow" style={{ marginBottom: 10 }}>Discipline</div>{CATEGORIES.map(c => <FilterOpt key={c.id} active={cat===c.id} onClick={() => setCat(c.id)} count={c.id==="all"?AGENTS.length:AGENTS.filter(a=>a.category===c.id).length}>{c.label}</FilterOpt>)}</div>
          <div><div className="eyebrow" style={{ marginBottom: 10 }}>Type</div>{["all","Autonomous","Pipeline","Assistant","Event-driven","Scheduled"].map(t => <FilterOpt key={t} active={type===t} onClick={() => setType(t)}>{t==="all"?"All types":t}</FilterOpt>)}</div>
          <div><div className="eyebrow" style={{ marginBottom: 10 }}>Pricing</div>{[["all","All"],["free","Free"],["paid","Paid"]].map(([id,l]) => <FilterOpt key={id} active={price===id} onClick={() => setPrice(id)}>{l}</FilterOpt>)}</div>
        </aside>
        <div>
          <div style={{ marginBottom: 18 }}><SearchField value={q} onChange={setQ} placeholder="Search by name, capability, or skill" /></div>
          <div style={{ fontSize: 13, color: "var(--text-3)", marginBottom: 10, fontFamily: "var(--font-mono)" }}>
            {filtered.length.toString().padStart(2,"0")} {filtered.length === 1 ? "result" : "results"}{q && <> · "{q}"</>}
          </div>
          {filtered.length === 0
            ? <div style={{ padding: 60, textAlign: "center", color: "var(--text-3)" }}>No agents match. Try fewer filters.</div>
            : <div>{filtered.map(a => <AgentRow key={a.id} agent={a} onOpen={onOpen} installed={INSTALLED.includes(a.id)} />)}</div>}
        </div>
      </div>
    </div>
  );
};

const FilterOpt = ({ active, onClick, children, count }) => (
  <button onClick={onClick} style={{
    display: "flex", alignItems: "center", gap: 8, padding: "6px 0", width: "100%",
    fontSize: 13.5, fontWeight: active ? 500 : 400, textAlign: "left",
    color: active ? "var(--text)" : "var(--text-3)",
    boxShadow: "inset 0 -1px 0 var(--hairline)",
  }}>
    <span style={{ flex: 1 }}>{children}</span>
    {active && <span style={{ width: 6, height: 6, borderRadius: 999, background: "var(--accent)" }} />}
    {count != null && <span style={{ fontSize: 11.5, color: "var(--text-4)", fontFamily: "var(--font-mono)" }}>{String(count).padStart(2,"0")}</span>}
  </button>
);

/* ─────────── Categories ─────────── */
const CategoriesView = ({ onOpen }) => (
  <div style={{ maxWidth: 1280, margin: "0 auto", padding: "0 36px 64px" }}>
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))", gap: 1, background: "var(--hairline)", border: "1px solid var(--hairline)" }}>
      {CATEGORIES.filter(c => c.id !== "all").map((cat, i) => {
        const sample = AGENTS.filter(a => a.category === cat.id);
        const count = sample.length;
        const c = `var(--${cat.hue})`;
        return (
          <button key={cat.id} onClick={() => onOpen?.(sample[0]?.id)}
            style={{ textAlign: "left", padding: 26, background: "var(--bg-elev)", display: "flex", flexDirection: "column", gap: 14, minHeight: 220, position: "relative" }}>
            <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between" }}>
              <span className="numeral" style={{ fontSize: 22, color: c }}>{String(i+1).padStart(2,"0")}</span>
              <span style={{ fontSize: 11.5, color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>{count} agents</span>
            </div>
            <div className="display" style={{ fontSize: 32, lineHeight: 1, marginTop: "auto" }}>{cat.label}</div>
            <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
              {sample.slice(0, 3).map(a => <div key={a.id} style={{ fontSize: 13, color: "var(--text-3)" }}>— {a.name}</div>)}
            </div>
            <div style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: 2, background: c }} />
          </button>
        );
      })}
    </div>
  </div>
);

/* ─────────── Installed ─────────── */
const InstalledView = ({ installedIds, onOpen }) => {
  const items = installedIds.map(id => AGENTS_BY_ID[id]).filter(Boolean);
  if (!items.length) return <div style={{ padding: 60, textAlign: "center", color: "var(--text-3)" }}>No agents installed yet.</div>;
  return (
    <div style={{ maxWidth: 1280, margin: "0 auto", padding: "0 36px 64px" }}>
      <section style={{ marginBottom: 56 }}>
        <div className="eyebrow" style={{ marginBottom: 14 }}>Live activity</div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: 1, background: "var(--hairline)", border: "1px solid var(--hairline)" }}>
          {[
            { agent: "Code Reviewer",  action: "Reviewing PR #4218",      eta: "12s",     hue: "c-moss",  active: true },
            { agent: "Research Scout", action: "Building morning digest", eta: "2m left", hue: "c-violet",active: true },
            { agent: "Ticket Triage",  action: "Queue clear · 14 today",  eta: "idle",    hue: "c-ocean", active: false },
          ].map((act, i) => (
            <div key={i} style={{ padding: 18, background: "var(--bg-elev)" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
                <span style={{ width: 6, height: 6, borderRadius: 999, background: act.active ? `var(--${act.hue})` : "var(--text-4)", animation: act.active ? "pulse 1.6s infinite" : "none" }} />
                <div style={{ fontSize: 13.5, fontWeight: 500 }}>{act.agent}</div>
                <div style={{ flex: 1 }} />
                <div style={{ fontSize: 11.5, color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>{act.eta}</div>
              </div>
              <div style={{ fontSize: 13, color: "var(--text-2)" }}>{act.action}</div>
            </div>
          ))}
        </div>
      </section>

      <div className="eyebrow" style={{ marginBottom: 14 }}>Your workshop · {items.length} agents</div>
      <div>
        {items.map(a => (
          <div key={a.id} style={{ display: "grid", gridTemplateColumns: "auto 1fr auto auto", gap: 18, alignItems: "center", padding: "18px 8px", boxShadow: "inset 0 -1px 0 var(--hairline)" }}>
            <AgentMark agent={a} size={40} />
            <div style={{ minWidth: 0 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span className="display" style={{ fontSize: 19 }}>{a.name}</span>
                <Pill tone="success">Active</Pill>
              </div>
              <div style={{ fontSize: 12.5, color: "var(--text-3)", marginTop: 2 }}>{a.tagline}</div>
            </div>
            <div style={{ display: "flex", gap: 18, fontSize: 12, color: "var(--text-3)", fontFamily: "var(--font-mono)" }} className="installed-stats">
              <span>142 runs</span><span>2m ago</span><span>98.7%</span>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <Button variant="secondary" size="sm" icon="settings" onClick={() => onOpen(a.id)}>Config</Button>
              <Button variant="primary" size="sm" icon="play">Run</Button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};

/* ─────────── Skills ─────────── */
const SkillsView = () => {
  const [tab, setTab] = useStateV("groups");
  const [q, setQ] = useStateV("");
  return (
    <div style={{ maxWidth: 1280, margin: "0 auto", padding: "0 36px 64px" }}>
      <div style={{ display: "flex", gap: 14, alignItems: "center", marginBottom: 22, flexWrap: "wrap" }}>
        <div style={{ flex: 1, minWidth: 240 }}><SearchField value={q} onChange={setQ} placeholder="Search 55 skills" /></div>
        <Tabs value={tab} onChange={setTab} items={[{ id: "groups", label: "Groups" }, { id: "all", label: "All skills" }]} />
      </div>

      {tab === "groups" ? (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))", gap: 1, background: "var(--hairline)", border: "1px solid var(--hairline)" }}>
          {SKILL_GROUPS.map((g, i) => {
            const c = `var(--${g.hue})`;
            return (
              <button key={g.id} style={{ textAlign: "left", padding: 22, background: "var(--bg-elev)", display: "flex", flexDirection: "column", gap: 10, minHeight: 170 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start" }}>
                  <span className="numeral" style={{ fontSize: 18, color: c }}>{String(i+1).padStart(2,"0")}</span>
                  <span style={{ fontSize: 11.5, color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>{g.count} skills</span>
                </div>
                <div className="display" style={{ fontSize: 24 }}>{g.id}</div>
                <div style={{ fontSize: 13, color: "var(--text-3)", lineHeight: 1.4 }}>{g.desc}</div>
              </button>
            );
          })}
        </div>
      ) : (
        <div>
          {SKILLS.filter(s => !q || s.name.toLowerCase().includes(q.toLowerCase()) || s.desc.toLowerCase().includes(q.toLowerCase())).map(s => (
            <div key={s.id} style={{ display: "grid", gridTemplateColumns: "auto 1fr auto auto auto", gap: 18, alignItems: "center", padding: "14px 8px", boxShadow: "inset 0 -1px 0 var(--hairline)" }}>
              <span style={{ width: 8, height: 8, borderRadius: 999, background: `var(--${s.hue})` }} />
              <div style={{ minWidth: 0 }}>
                <div style={{ fontFamily: "var(--font-mono)", fontSize: 13.5, fontWeight: 500 }}>{s.name}</div>
                <div style={{ fontSize: 12.5, color: "var(--text-3)", marginTop: 1 }}>{s.desc}</div>
              </div>
              <Pill>{s.group}</Pill>
              <span style={{ fontSize: 12, color: "var(--text-3)", fontFamily: "var(--font-mono)", minWidth: 60, textAlign: "right" }}>{s.calls}</span>
              <Button variant="ghost" size="sm" icon="plus">Add</Button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

Object.assign(window, { DiscoverView, SearchView, CategoriesView, InstalledView, SkillsView });
