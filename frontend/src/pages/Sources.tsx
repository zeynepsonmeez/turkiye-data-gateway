import { HealthBadge } from "../components/badges";
import { Panel } from "../components/controls";
import { PageHeader } from "../components/Layout";
import { QueryView } from "../components/states";
import { formatDateTime, formatRelative } from "../lib/format";
import { sourceTitle } from "../lib/messages";
import { usePreferences } from "../lib/preferences";
import { useSources } from "../lib/queries";

export function Sources() {
  const { t, lang } = usePreferences();
  const sources = useSources();

  return (
    <>
      <PageHeader title={t("status.title")} lead={t("status.lead")} />
      <Panel>
        <QueryView query={sources} rows={4}>
          {(data) => (
            <div className="table-scroll">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">{t("status.col.source")}</th>
                    <th scope="col">{t("status.col.health")}</th>
                    <th scope="col">{t("status.col.lastSuccess")}</th>
                    <th scope="col" className="align-end hide-narrow">
                      {t("status.col.interval")}
                    </th>
                    <th scope="col" className="align-end hide-narrow">
                      {t("status.col.records")}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.map((s) => (
                    <tr key={s.name}>
                      <th scope="row">
                        <span className="source-name">{sourceTitle(t, s)}</span>
                        <a className="source-attribution" href={s.homepage} rel="noreferrer noopener">
                          {s.attribution}
                        </a>
                      </th>
                      <td>
                        <HealthBadge health={s.health} />
                      </td>
                      <td>
                        {s.last_success_at ? (
                          <time dateTime={s.last_success_at} title={formatDateTime(s.last_success_at, lang)}>
                            {formatRelative(s.last_success_at, lang)}
                          </time>
                        ) : (
                          <span className="faint">{t("status.never")}</span>
                        )}
                      </td>
                      <td className="num align-end hide-narrow">
                        {t("status.minutes", { value: Math.round(s.interval_seconds / 60) })}
                      </td>
                      <td className="num align-end hide-narrow">{s.last_record_count ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </QueryView>
      </Panel>
    </>
  );
}
