export type Original = {
  path: string;
  key: string;
  first: number;
  last: number;
  text: string;
  date: string | null;
  updated: boolean;
  source_id: number | null;
};
export type Result = { text: string; refs: string[]; originals?: Original[] };
export type Update = {
  state?: string;
  content?: Result[];
  reason?: string;
  message?: string;
  attempt?: string;
  seq?: number;
  kind?: string;
  text?: string;
  pending?: boolean;
};
export function subscribe(id: string, receive: (e: Update) => void) {
  const source = new EventSource(
    "/api/jobs/" + encodeURIComponent(id) + "/stream",
  );
  let seq = 0;
  source.onmessage = (e) => {
    const item = JSON.parse(e.data) as Update;
    if (item.seq && item.seq <= seq) return;
    if (item.seq) seq = item.seq;
    if (item.state) source.close();
    receive(item);
  };
  source.onerror = () => {
    if (source.readyState === EventSource.CLOSED)
      receive({ state: "unavailable" });
  };
  return () => source.close();
}
