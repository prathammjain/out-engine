import { useLab } from "../state";

const LABELS: Record<string, string> = {
  batting_skill_weight: "Batting skill",
  bowling_skill_weight: "Bowling skill",
  matchup_weight: "Pace/spin matchups",
  settle_weight: "Settling in",
  intent_sensitivity: "Situation → intent",
  intent_effect: "Intent effect",
  conditions_weight: "Pitch effect",
  match_form_sd: "Day-to-day form",
  boundary_scale: "Boundary rate",
  wicket_scale: "Wicket rate",
  extras_scale: "Extras rate",
  captain_temperature: "Captain randomness",
};

export function ParamsPanel() {
  const { meta, params, defaults, changedParams, setParam, resetParams } = useLab();
  if (!meta) return null;
  return (
    <details className="panel" open>
      <summary>
        <h2>Engine settings</h2>
      </summary>
      <div className="row spread" style={{ marginBottom: 6 }}>
        <span className="hint" style={{ margin: 0 }}>
          {changedParams.length === 0 ? "All at calibrated defaults" : `${changedParams.length} changed from defaults`}
        </span>
        {changedParams.length > 0 && <button className="btn btn-quiet" onClick={resetParams}>Reset all</button>}
      </div>
      {meta.params.map((p) => {
        const value = params[p.name] ?? p.default;
        const changed = changedParams.includes(p.name);
        const step = p.max - p.min > 2 ? 0.05 : 0.01;
        return (
          <div className="param" key={p.name}>
            <div className="param-top">
              <label className="param-name" htmlFor={`param-${p.name}`}>
                {changed && <span className="changed-dot" aria-hidden />}{LABELS[p.name] ?? p.name}
              </label>
              <span className={`param-value${changed ? " changed" : ""}`}>
                {value.toFixed(2)}
                {changed && (
                  <button className="btn btn-quiet small" onClick={() => setParam(p.name, defaults[p.name])}
                          aria-label={`Reset ${LABELS[p.name] ?? p.name}`}>reset</button>
                )}
              </span>
            </div>
            <p className="param-desc">{p.description}</p>
            <input id={`param-${p.name}`} type="range" min={p.min} max={p.max} step={step} value={value}
                   onChange={(e) => setParam(p.name, Number(e.target.value))} />
          </div>
        );
      })}
    </details>
  );
}
