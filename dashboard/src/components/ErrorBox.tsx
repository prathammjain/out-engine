import { ApiError } from "../api";

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error instanceof ApiError ? error : null;
  return (
    <div className="error" role="alert">
      {e ? e.message : String((error as Error).message ?? error)}
      {e && e.issues.length > 0 && (
        <ul>{e.issues.map((i, k) => <li key={k}><strong>{i.field}</strong>: {i.message}</li>)}</ul>
      )}
    </div>
  );
}
