/* global React, Icon, Button, Pill, AgentMark, Sheet, AGENTS_BY_ID */
const { useState: useStateIF } = React;

const InstallFlow = ({ agentId, onClose, onComplete }) => {
  const agent = AGENTS_BY_ID[agentId];
  const [step, setStep] = useStateIF(0);
  const [perms, setPerms] = useStateIF(() => Object.fromEntries((agent?.permissions || []).map(p => [p, true])));
  const [done, setDone] = useStateIF(false);
  if (!agent) return null;
  const c = `var(--${agent.hue})`;
  const steps = ["Permissions", "Connect", "Configure", "Install"];

  const onConfirm = () => { setStep(3); setTimeout(() => setDone(true), 1700); };

  return (
    <Sheet open={!!agentId} onClose={onClose} width={580}>
      <div style={{ padding: "22px 32px 20px", boxShadow: "inset 0 -1px 0 var(--hairline)" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 18 }}>
          <button onClick={() => step === 0 ? onClose() : setStep(s => Math.max(0, s - 1))}
            style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 13, color: "var(--text-2)" }}>
            <Icon name="chevronLeft" size={16} strokeWidth={1.7} />{step === 0 ? "Cancel" : "Back"}
          </button>
          <div className="eyebrow">Install — {steps[step]}</div>
          <button onClick={onClose} style={{ width: 28, height: 28, borderRadius: 999, border: "1px solid var(--hairline-strong)", color: "var(--text-2)", display: "grid", placeItems: "center" }}>
            <Icon name="close" size={13} strokeWidth={1.8} />
          </button>
        </div>
        <div style={{ display: "flex", gap: 6, marginBottom: 18 }}>
          {steps.map((_, i) => (
            <div key={i} style={{ flex: 1, height: 2, background: i <= step ? c : "var(--hairline)", transition: "background 0.3s" }} />
          ))}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
          <AgentMark agent={agent} size={42} />
          <div>
            <div className="display" style={{ fontSize: 22, lineHeight: 1.05 }}>{agent.name}</div>
            <div style={{ fontSize: 12, color: "var(--text-3)", marginTop: 2, fontFamily: "var(--font-mono)" }}>Step {step + 1} of {steps.length}</div>
          </div>
        </div>
      </div>

      <div style={{ flex: 1, overflowY: "auto", padding: "22px 32px" }}>
        {step === 0 && (
          <>
            <div className="eyebrow" style={{ marginBottom: 8 }}>Permissions requested</div>
            <p style={{ fontSize: 13.5, color: "var(--text-3)", marginBottom: 16 }}>The agent runs only when everything required is granted. You can revoke later.</p>
            {agent.permissions.map((p, i) => (
              <div key={p} style={{ display: "flex", alignItems: "center", gap: 12, padding: "14px 0", boxShadow: i < agent.permissions.length - 1 ? "inset 0 -1px 0 var(--hairline)" : "none" }}>
                <Icon name="lock" size={14} color="var(--text-3)" strokeWidth={1.6} />
                <div style={{ flex: 1, fontSize: 14 }}>{p}</div>
                <Toggle on={perms[p]} onChange={() => setPerms(s => ({ ...s, [p]: !s[p] }))} />
              </div>
            ))}
          </>
        )}

        {step === 1 && (
          <>
            <div className="eyebrow" style={{ marginBottom: 8 }}>Connect accounts</div>
            <p style={{ fontSize: 13.5, color: "var(--text-3)", marginBottom: 16 }}>This agent uses {agent.tools.length} skills. Connect the accounts they reach.</p>
            {[
              { name: "GitHub", account: "alice@openlayer · 4 orgs", connected: true },
              { name: "Slack",  account: "openlayer.slack.com",     connected: true },
              { name: "Linear", account: "Not connected",            connected: false },
            ].map((x, i, arr) => (
              <div key={x.name} style={{ display: "flex", alignItems: "center", gap: 14, padding: "14px 0", boxShadow: i < arr.length - 1 ? "inset 0 -1px 0 var(--hairline)" : "none" }}>
                <div style={{ flex: 1 }}>
                  <div style={{ fontSize: 14, fontWeight: 500 }}>{x.name}</div>
                  <div style={{ fontSize: 12, color: "var(--text-3)", marginTop: 2 }}>{x.account}</div>
                </div>
                {x.connected ? <Pill tone="success">Connected</Pill> : <Button variant="primary" size="sm">Connect</Button>}
              </div>
            ))}
          </>
        )}

        {step === 2 && (
          <>
            <div className="eyebrow" style={{ marginBottom: 8 }}>Configure</div>
            <p style={{ fontSize: 13.5, color: "var(--text-3)", marginBottom: 16 }}>Most teams keep the defaults. Editable later.</p>
            <ConfigField label="Trigger">
              <select style={selectStyle} defaultValue="webhook">
                <option value="webhook">Webhook (real-time)</option>
                <option value="schedule">Schedule</option>
                <option value="manual">Manual only</option>
              </select>
            </ConfigField>
            <ConfigField label="Repository scope"><input style={inputStyle} defaultValue="org/* (all repos)" /></ConfigField>
            <ConfigField label="Auto-approve trivial"><Toggle defaultOn /></ConfigField>
            <ConfigField label="Max runs / day" last><input style={inputStyle} type="number" defaultValue={500} /></ConfigField>
          </>
        )}

        {step === 3 && (
          <div style={{ padding: "32px 0 16px", textAlign: "center" }}>
            {!done ? (
              <>
                <div style={{ width: 64, height: 64, margin: "0 auto 18px", border: "1.5px solid var(--hairline)", borderTopColor: c, borderRadius: 999, animation: "spin 1s linear infinite" }} />
                <div className="display" style={{ fontSize: 28, marginBottom: 6 }}>Installing {agent.name}</div>
                <p style={{ fontSize: 13.5, color: "var(--text-3)" }}>Provisioning runtime, mounting skills, connecting accounts.</p>
                <div style={{ marginTop: 22, maxWidth: 280, marginLeft: "auto", marginRight: "auto", textAlign: "left" }}>
                  {["Verifying signatures", "Mounting skills", "Linking connectors", "Booting sandbox"].map((s, i) => (
                    <div key={s} style={{ display: "flex", alignItems: "center", gap: 10, padding: "6px 0", fontSize: 13, color: "var(--text-2)", animation: `slideIn 0.4s ${i*0.12}s var(--ease-out) both` }}>
                      <Icon name="check" size={13} strokeWidth={2} color="var(--success)" /> {s}
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <>
                <div style={{ width: 64, height: 64, margin: "0 auto 18px", borderRadius: 999, border: `1.5px solid ${c}`, color: c, display: "grid", placeItems: "center" }}>
                  <Icon name="check" size={28} strokeWidth={1.8} />
                </div>
                <div className="display" style={{ fontSize: 32, marginBottom: 6 }}>Ready to run.</div>
                <p style={{ fontSize: 14, color: "var(--text-3)", maxWidth: 320, margin: "0 auto 22px" }}>{agent.name} is in your workshop. Trigger it manually or wait for an event.</p>
                <div style={{ display: "flex", gap: 8, justifyContent: "center" }}>
                  <Button variant="primary" size="md" icon="play" onClick={() => { onComplete?.(agent.id); onClose(); }}>Run now</Button>
                  <Button variant="secondary" size="md" onClick={() => { onComplete?.(agent.id); onClose(); }}>Done</Button>
                </div>
              </>
            )}
          </div>
        )}
      </div>

      {step < 3 && (
        <div style={{ padding: "14px 32px", boxShadow: "inset 0 1px 0 var(--hairline)", display: "flex", gap: 8 }}>
          <Button variant="ghost" size="md" onClick={onClose}>Cancel</Button>
          <div style={{ flex: 1 }} />
          <Button variant="primary" size="md" iconRight="arrowRight" onClick={() => step === 2 ? onConfirm() : setStep(s => s + 1)}>
            {step === 2 ? `Install — ${agent.price}` : "Continue"}
          </Button>
        </div>
      )}
    </Sheet>
  );
};

const ConfigField = ({ label, children, last }) => (
  <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "12px 0", boxShadow: last ? "none" : "inset 0 -1px 0 var(--hairline)" }}>
    <div style={{ flex: 1, fontSize: 14 }}>{label}</div>
    <div>{children}</div>
  </div>
);

const inputStyle = {
  background: "var(--bg-elev-2)", border: "1px solid var(--hairline)",
  borderRadius: 6, padding: "6px 10px", fontSize: 13, color: "var(--text)",
  outline: "none", minWidth: 200, textAlign: "right",
  fontFamily: "var(--font-mono)",
};
const selectStyle = { ...inputStyle, padding: "6px 26px 6px 10px", appearance: "none" };

const Toggle = ({ on: onProp, defaultOn, onChange }) => {
  const [internal, setInternal] = useStateIF(!!defaultOn);
  const on = onProp ?? internal;
  const set = () => { if (onProp == null) setInternal(s => !s); onChange?.(); };
  return (
    <button onClick={set} style={{
      width: 38, height: 22, borderRadius: 999, padding: 2,
      background: on ? "var(--text)" : "var(--bg-tint-2)",
      transition: "background 0.2s", display: "flex", alignItems: "center",
      border: "1px solid var(--hairline)",
    }}>
      <span style={{
        width: 16, height: 16, borderRadius: 999, background: "var(--bg-elev)",
        boxShadow: "0 1px 2px rgba(0,0,0,0.2)",
        transform: on ? "translateX(16px)" : "translateX(0)",
        transition: "transform 0.22s var(--ease-spring)",
      }} />
    </button>
  );
};

Object.assign(window, { InstallFlow, Toggle });
