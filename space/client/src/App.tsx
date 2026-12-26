import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { SafeAreaTopScrim } from "@hatch/space-sdk/client";
import { api, type ApiResponse } from "./api";

type Edition = ApiResponse<typeof api, "listeditions">["editions"][number];
type Item = Edition["items"][number];

function slotLabel(slot: Edition["slot"]): string {
  return slot === "morning" ? "朝刊" : "夕刊";
}

function ItemCard({ item }: { item: Item }) {
  return (
    <article
      className="rounded-2xl border p-4"
      style={{ background: "var(--surface)", borderColor: "var(--border)" }}
    >
      <div className="flex flex-wrap items-center gap-2 text-xs" style={{ color: "var(--dim)" }}>
        {item.tag && (
          <span
            className="rounded-full px-2 py-0.5 font-semibold"
            style={{ background: "var(--surface-alt)", color: "var(--accent)" }}
          >
            {item.tag}
          </span>
        )}
        {item.sourceName && <span>{item.sourceName}</span>}
        {item.publishedAt && <span>{item.publishedAt}</span>}
      </div>
      <h2 className="font-mincho mt-2 text-xl font-bold leading-snug break-words">
        <a href={item.sourceUrl} target="_blank" rel="noreferrer" className="underline decoration-1 underline-offset-4">
          {item.title}
        </a>
      </h2>
      {item.summary && <p className="mt-2 text-sm leading-6 break-words">{item.summary}</p>}
      {item.selectionReason && (
        <p className="mt-3 border-l-4 pl-3 text-sm leading-6 break-words" style={{ borderColor: "var(--accent)", color: "var(--dim)" }}>
          選定理由：{item.selectionReason}
        </p>
      )}
    </article>
  );
}

export function App() {
  const query = useQuery({
    queryKey: ["editions"],
    queryFn: () => api.listeditions({ limit: 30 }),
  });
  const editions = useMemo(() => query.data?.editions ?? [], [query.data]);
  const [selectedId, setSelectedId] = useState<string>("");
  const selected = editions.find((edition) => edition.editionId === selectedId) ?? editions[0];

  return (
    <div className="min-h-screen" style={{ background: "var(--bg)", color: "var(--text)" }}>
      <SafeAreaTopScrim />
      <main className="mx-auto w-full max-w-3xl px-4 pb-12">
        <header className="border-b-4 py-6" style={{ borderColor: "var(--text)" }}>
          <p className="text-xs font-bold tracking-[0.3em]" style={{ color: "var(--accent)" }}>
            FINITE EDITION
          </p>
          <h1 className="font-mincho mt-1 text-4xl font-black">捗り便</h1>
          <p className="mt-2 text-sm" style={{ color: "var(--dim)" }}>
            流れ続けるフィードではなく、読み切れる版を届けます。
          </p>
        </header>

        {query.isLoading && <p className="py-10 text-center">紙面を開いています…</p>}
        {query.isError && (
          <div className="py-10 text-center">
            <p>紙面を読み込めませんでした。</p>
            <button
              type="button"
              onClick={() => query.refetch()}
              className="mt-4 rounded-full px-5 font-semibold"
              style={{ background: "var(--accent)", color: "var(--on-accent)" }}
            >
              もう一度開く
            </button>
          </div>
        )}

        {!query.isLoading && !query.isError && editions.length === 0 && (
          <section className="py-14 text-center">
            <h2 className="font-mincho text-2xl font-bold">まだ版がありません</h2>
            <p className="mt-2 text-sm" style={{ color: "var(--dim)" }}>
              最初の紙面が登録されると、ここに表示されます。
            </p>
          </section>
        )}

        {selected && (
          <>
            <section className="flex flex-wrap items-end justify-between gap-3 py-5">
              <div>
                <p className="text-sm font-semibold" style={{ color: "var(--accent)" }}>
                  {selected.date}・{slotLabel(selected.slot)}
                </p>
                <h2 className="font-mincho mt-1 text-3xl font-bold break-words">{selected.title}</h2>
                <p className="mt-1 text-xs" style={{ color: "var(--dim)" }}>
                  {selected.items.length}件
                </p>
              </div>
              <label className="text-sm">
                <span className="sr-only">過去版を選ぶ</span>
                <select
                  value={selected.editionId}
                  onChange={(event) => setSelectedId(event.target.value)}
                  className="rounded-full border px-3"
                  style={{ background: "var(--surface)", borderColor: "var(--border)", color: "var(--text)" }}
                >
                  {editions.map((edition) => (
                    <option key={edition.editionId} value={edition.editionId}>
                      {edition.date} {slotLabel(edition.slot)}
                    </option>
                  ))}
                </select>
              </label>
            </section>

            <section className="grid gap-4">
              {selected.items.map((item) => (
                <ItemCard key={item.position} item={item} />
              ))}
            </section>

            <footer className="mt-8 flex justify-center">
              <button
                type="button"
                onClick={() => query.refetch()}
                className="rounded-full border px-5 text-sm font-semibold"
                style={{ background: "var(--surface)", borderColor: "var(--border)" }}
              >
                紙面を更新
              </button>
            </footer>
          </>
        )}
      </main>
    </div>
  );
}
