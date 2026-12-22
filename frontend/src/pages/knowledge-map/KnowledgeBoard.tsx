import { useCallback, useEffect, useState } from 'react'
import { api, type WikiRagBoard, type WikiRagBoardCard } from '../../api'
import { useT } from '../../i18n/LocaleContext'
import { useToast } from '../../ToastContext'

const EMPTY: WikiRagBoard = { counts: {}, columns: [], map: [], mermaid: '' }

export function KnowledgeBoard({ onOpenDocument }: { onOpenDocument?: (id: number) => void }) {
  const t = useT()
  const toast = useToast()
  const [board, setBoard] = useState<WikiRagBoard>(EMPTY)
  const [busy, setBusy] = useState(false)
  const [selected, setSelected] = useState<WikiRagBoardCard | null>(null)

  const load = useCallback(() => {
    void api
      .wikiRagBoard()
      .then(setBoard)
      .catch(() => toast.error(t('knowledgeMap.loadError')))
  }, [t, toast])

  useEffect(() => {
    load()
  }, [load])

  async function rebuild() {
    setBusy(true)
    try {
      setBoard(await api.wikiRagBoardRebuild())
    } catch {
      toast.error(t('knowledgeMap.loadError'))
    } finally {
      setBusy(false)
    }
  }

  const columnTitle = (id: string) => {
    const key = `knowledgeMap.board.${id}` as const
    return t(key as 'knowledgeMap.board.summary')
  }

  return (
    <div className="km-board">
      <div className="km-board-bar">
        <p>
          {t('knowledgeMap.boardCounts', {
            entities: board.counts.entities ?? 0,
            conflicts: board.counts.conflicts ?? 0,
            sources: board.counts.sources ?? 0,
          })}
        </p>
        <p className="km-board-legend">{t('knowledgeMap.boardLegend')}</p>
        <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2.5 !py-1 text-[11px]" disabled={busy} onClick={() => void rebuild()}>
          {busy ? t('knowledgeMap.boardBusy') : t('knowledgeMap.boardRebuild')}
        </button>
      </div>
      {board.map?.length ? (
        <div className="km-board-map">
          {board.map.map((group) => (
            <section key={group.id} className="km-board-map-group">
              <h3>{group.title}</h3>
              <div>
                {group.nodes.map((node) => (
                  <span key={node.id} className={`km-board-node is-${node.status || 'active'}`}>
                    {node.title}
                  </span>
                ))}
              </div>
            </section>
          ))}
        </div>
      ) : null}
      <div className="km-board-lanes">
        {board.columns.map((column) => (
          <section key={column.id} className={`km-board-lane is-${column.id}`}>
            <header>
              <h2>{columnTitle(column.id)}</h2>
              <span>{column.cards.length}</span>
            </header>
            <div className="km-board-cards">
              {column.cards.length ? (
                column.cards.map((card) => (
                  <button
                    key={card.id}
                    type="button"
                    className={`km-board-card is-${card.status || 'active'}`}
                    onClick={() => setSelected(card)}
                  >
                    <strong>{card.title}</strong>
                    {card.fields && Object.keys(card.fields).length ? (
                      <span className="km-board-fields">
                        {Object.entries(card.fields)
                          .slice(0, 4)
                          .map(([key, value]) => (
                            <i key={key}>
                              {key}: {value}
                            </i>
                          ))}
                      </span>
                    ) : card.detail ? (
                      <span>{card.detail}</span>
                    ) : null}
                    {card.last_change ? <em>{card.last_change}</em> : null}
                  </button>
                ))
              ) : (
                <p className="km-board-empty">{t('knowledgeMap.boardEmpty')}</p>
              )}
            </div>
          </section>
        ))}
      </div>
      {selected ? (
        <aside className="km-board-detail">
          <strong>{selected.title}</strong>
          <p>{selected.id}</p>
          {selected.fields && Object.keys(selected.fields).length ? (
            <ul className="km-board-detail-fields">
              {Object.entries(selected.fields).map(([key, value]) => (
                <li key={key}>
                  <b>{key}</b> {value}
                </li>
              ))}
            </ul>
          ) : (
            <p>{selected.detail}</p>
          )}
          {selected.last_change ? <p>{selected.last_change}</p> : null}
          {selected.doc_id ? (
            <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2.5 !py-1 text-xs" onClick={() => onOpenDocument?.(selected.doc_id!)}>
              {t('knowledgeMap.openDoc')}
            </button>
          ) : null}
        </aside>
      ) : null}
    </div>
  )
}
