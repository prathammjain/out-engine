export function WinBar({ a, b, tie, nameA, nameB }: { a: number; b: number; tie: number; nameA: string; nameB: string }) {
  const segs = [
    { key: "a", share: a, color: "var(--series-a)", label: nameA },
    { key: "tie", share: tie, color: "var(--baseline)", label: "Tie" },
    { key: "b", share: b, color: "var(--series-b)", label: nameB },
  ].filter((s) => s.share > 0);
  return (
    <div>
      <div style={{ display: "flex", gap: 2, height: 18 }} role="img"
           aria-label={`${nameA} win ${(100 * a).toFixed(1)}%, tie ${(100 * tie).toFixed(1)}%, ${nameB} win ${(100 * b).toFixed(1)}%`}>
        {segs.map((s, i) => (
          <div key={s.key} title={`${s.label}: ${(100 * s.share).toFixed(1)}%`} style={{
            width: `${100 * s.share}%`, background: s.color,
            borderRadius: `${i === 0 ? 4 : 0}px ${i === segs.length - 1 ? 4 : 0}px ${i === segs.length - 1 ? 4 : 0}px ${i === 0 ? 4 : 0}px`,
          }} />
        ))}
      </div>
      <div className="row spread small" style={{ marginTop: 6 }}>
        <span className="legend-key"><i className="box" style={{ background: "var(--series-a)" }} />{nameA} <strong>{(100 * a).toFixed(1)}%</strong></span>
        <span className="legend-key"><i className="box" style={{ background: "var(--baseline)" }} />Tie {(100 * tie).toFixed(1)}%</span>
        <span className="legend-key"><i className="box" style={{ background: "var(--series-b)" }} />{nameB} <strong>{(100 * b).toFixed(1)}%</strong></span>
      </div>
    </div>
  );
}
