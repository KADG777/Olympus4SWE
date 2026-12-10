import { useState } from "react";

import type { RunProjection, WorkflowSummary } from "../api/types";
import { useT } from "../i18n";
import { NODE_LABELS, WORKFLOW_STATUS_TEXT } from "../lib/labels";
import { ArchitectureGraphHost } from "./GraphHost";
import { Badge, KeyValues, Row } from "./ui";
import "../styles/architecture.css";

type WorkflowGraph = WorkflowSummary["graph"];
type NodeStatuses = RunProjection["workflow"]["node_statuses"];

export function WorkflowTopology({ graph, graphKey, statuses, onInspect }: {
  graph: WorkflowGraph;
  graphKey: string;
  statuses?: NodeStatuses;
  onInspect?: (nodeId: string) => void;
}) {
  const t = useT();
  const [selected, setSelected] = useState("");
  const definitions = new Map(graph.nodes.map(node => [node.name, node]));
  const ids = new Set(definitions.keys());
  if (graph.edges.some(edge => edge.target === "END")) ids.add("END");
  const label = (id: string) => id === "END" ? t("流程结束") : (NODE_LABELS[id] || id);
  const nodes = Array.from(ids, id => {
    const node = definitions.get(id);
    return {
      id,
      name: label(id),
      requirements: node ? [node.kind] : [],
    };
  });
  const edges = graph.edges.filter(edge => ids.has(edge.source) && ids.has(edge.target));
  const active = ids.has(selected) ? selected : "";
  const node = definitions.get(active);
  const status = node && statuses?.[node.name];
  const routes = (direction: "source" | "target") => {
    const candidates = edges.filter(edge => edge[direction] === active);
    return candidates.length ? (
      <div className="architecture-links">
        {candidates.map(edge => {
          const next = direction === "source" ? edge.target : edge.source;
          return (
            <button key={JSON.stringify(edge)} type="button" className="btn"
              onClick={() => setSelected(next)}>
              {label(next)}
              {edge.conditional && <small>{t("条件分支")}</small>}
            </button>
          );
        })}
      </div>
    ) : <p>{t("（无）")}</p>;
  };

  return (
    <section className="design-architecture workflow-topology" aria-label={t("工作流拓扑详情")}>
      <div className="architecture-grid">
        <div className="architecture-canvas">
          <ArchitectureGraphHost
            runId={graphKey}
            ariaLabel={t("工作流拓扑图")}
            nodes={nodes}
            edges={edges.map(edge => ({ ...edge, id: JSON.stringify(edge), contracts: [] }))}
            showDependencies
            selection={active ? { kind: "module", id: active } : undefined}
            onSelect={selection => setSelected(selection.id)}
          />
          {edges.some(edge => edge.conditional) && <p className="workflow-topology-legend card-note">
            <span aria-hidden="true" />{t("虚线表示条件分支")}
          </p>}
        </div>
        <aside className="architecture-details">
          <div className="architecture-inspector-header">
            <label className="architecture-picker">
              {t("定位工作流节点")}
              <select className="field" value={active} onChange={event => setSelected(event.currentTarget.value)}>
                <option value="">{t("选择节点")}</option>
                {nodes.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </label>
          </div>
          {active ? <>
            <div className="architecture-inspector-section">
              <h5 className="architecture-selection">
                {label(active)}
                {graph.start.includes(active) && <Badge>{t("流程入口")}</Badge>}
              </h5>
              {node && <KeyValues>
                <Row label={t("节点类型")} mono>{node.kind}</Row>
                {(node.god || node.role) && <Row label={t("执行角色")}>
                  {[node.god, node.role].filter(Boolean).join(" · ")}
                </Row>}
                {status && <Row label={t("节点状态")}>{WORKFLOW_STATUS_TEXT[status] || status}</Row>}
              </KeyValues>}
            </div>
            <div className="architecture-inspector-section">
              <h5>{t("前置节点")}</h5>{routes("target")}
              <h5>{t("后续节点")}</h5>{routes("source")}
              {node && onInspect && <button type="button" className="btn"
                onClick={() => onInspect(node.name)}>{t("查看节点事件")}</button>}
            </div>
          </> : <p className="architecture-empty">{t("选择节点以查看其类型、角色和流转关系。")}</p>}
        </aside>
      </div>
    </section>
  );
}
