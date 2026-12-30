// The diagram on a workflow's page. The form's hidden fields have the values, and settings.js saves
// them: this draws them, and hands back each change. README.md says how to build it.
import React, { createContext, useContext, useEffect, useRef, useState } from "react";
import "./flow.css";
import { createRoot } from "react-dom/client";
import { Background, BaseEdge, Controls, EdgeLabelRenderer, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, useNodesState, useReactFlow, useUpdateNodeInternals } from "@xyflow/react";

const WIDTH = 250, HEIGHT = 62, GAP = 52, START = 40, END = 70;
const STEP = HEIGHT + GAP;
const top = (i) => START + GAP + i * STEP;
const within = (i, last) => Math.max(0, Math.min(last, i));
let count = 0;
const made = (role) => ({ id: `step-${++count}`, role });
const rolesOf = (flow) => flow.steps.map((x) => x.role);
const same = (one, two) => JSON.stringify(one) === JSON.stringify(two);
const plain = (flow) => ({ steps: rolesOf(flow), then: flow.then, returns: flow.returns });

// The step that a check sends the card back to: null if it isn't a check, -1 if there's no such earlier step.
const target = (flow, i) => {
  const role = flow.returns[flow.steps[i].role];
  return role ? rolesOf(flow).slice(0, i).lastIndexOf(role) : null;
};

// Each check has a tip of its own at the step it sends cards back to, or one would cover the other. The
// nearest check's is the lowest, so that no two arrows cross.
const tip = (n, all) => (all === 1 ? HEIGHT * 0.7 : HEIGHT - 8 - n * Math.min(20, 44 / (all - 1)));

const checksOf = (flow, to) => flow.steps.map((_, i) => i).filter((i) => target(flow, i) === to);

const Shared = createContext();
const Button = (props) => <button type="button" {...props} />;
const fixed = { isConnectable: false };

function Step({ id, data }) {
  const { remove } = useContext(Shared), moved = useUpdateNodeInternals(), all = Math.max(1, data.checks);
  useEffect(() => moved(id), [all]);
  return (
    <div className={`step ${data.look}`}>
      <Handle type="target" id="in" position={Position.Top} {...fixed} />
      <Handle type="source" id="out" position={Position.Bottom} {...fixed} />
      {Array.from({ length: all }, (_, n) => <Handle key={n} type="target" id={`back-in-${n}`} position={Position.Right} style={{ top: tip(n, all) }} isConnectableStart={false} />)}
      <Handle type="source" id="back-out" position={Position.Right} style={{ top: "30%" }} isConnectableStart={false} />
      <span className="grip" aria-hidden="true" />
      <b>{data.role}</b>
      <small>{data.about}</small>
      <Button className="x nodrag" tabIndex={-1} aria-label={`Take out ${data.role}`} onClick={(event) => (event.stopPropagation(), remove(id))}>×</Button>
    </div>
  );
}
const Start = () => (
  <div className="end start" style={{ width: WIDTH }}>
    A card starts
    <Handle type="source" id="out" position={Position.Bottom} {...fixed} />
  </div>
);
const Slot = ({ data }) => <div className="slot">{data.role} comes here</div>;
function Yes() {
  const { flow, info, follow } = useContext(Shared);
  return (
    <div className="end you" style={{ width: WIDTH }}>
      <Handle type="target" id="in" position={Position.Top} {...fixed} />
      <b>Your yes</b>
      <label className="nodrag nopan">
        then{" "}
        <select aria-label="After your yes" value={flow.then} onChange={(event) => follow(event.target.value)}>
          <option value="">the card is done</option>
          {Object.keys(info.flows).filter((x) => x !== info.flow).map((x) => <option key={x} value={x}>{x} starts</option>)}
        </select>
      </label>
    </div>
  );
}

function Line({ sourceX, sourceY, targetX, targetY, data, markerEnd }) {
  const { info, flow, menu, setMenu, insert } = useContext(Shared);
  const up = data.i > 1 && data.i === flow.steps.length; // There, it would be cut off below.
  const open = menu === data.i, x = (sourceX + targetX) / 2, y = (sourceY + targetY) / 2;
  return (
    <>
      <BaseEdge path={`M${sourceX} ${sourceY}L${targetX} ${targetY}`} markerEnd={markerEnd} style={{ stroke: "var(--muted)", strokeWidth: 1.6 }} />
      <EdgeLabelRenderer>
        <Button className={`plus nopan ${open ? "on" : ""}`} aria-label={`Add step ${data.i + 1}`} aria-expanded={open} style={{ transform: `translate(-50%, -50%) translate(${x}px, ${y - 3}px)` }} onClick={() => setMenu(open ? null : data.i)}>+</Button>
        {open && (
          <div className="menu nopan nowheel" style={{ transform: `translate(${x + 20}px, ${y + (up ? 14 : -14)}px)${up ? " translateY(-100%)" : ""}` }}>
            {info.roles.map((role) => <Button key={role.name} onClick={() => insert(role.name, data.i)}>{role.name}</Button>)}
          </div>
        )}
      </EdgeLabelRenderer>
    </>
  );
}
function Back({ sourceX, sourceY, targetX, targetY, data, markerEnd }) {
  const x = Math.max(sourceX, targetX) + 26 + (data.span - 1) * 24, r = 12;
  const path = `M${sourceX} ${sourceY}H${x - r}Q${x} ${sourceY} ${x} ${sourceY - r}V${targetY + r}Q${x} ${targetY} ${x - r} ${targetY}H${targetX + 2}`;
  return <BaseEdge path={path} markerEnd={markerEnd} interactionWidth={18} style={{ stroke: "var(--accent)", strokeWidth: data.on ? 2.6 : 1.6, strokeDasharray: "6 4", opacity: data.off ? 0.35 : 1 }} />;
}
const nodeTypes = { step: Step, start: Start, yes: Yes, slot: Slot };
const edgeTypes = { line: Line, back: Back };
const arrow = (color) => ({ type: MarkerType.ArrowClosed, color, width: 16, height: 16 });

function Diagram({ info, value, change }) {
  const [flow, setFlow] = useState(() => ({ ...value, steps: value.steps.map(made) }));
  const [past, setPast] = useState([]);
  const [chosen, setChosen] = useState(null);
  const [menu, setMenu] = useState(null);
  const [slot, setSlot] = useState(null); // Where a role that's dragged in would come.
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const { fitView, screenToFlowPosition } = useReactFlow();
  const now = useRef(flow), canvas = useRef(), dragged = useRef(null), before = useRef(null), picked = useRef(null);

  const show = (next) => {
    now.current = next;
    setFlow(next);
  };
  const tell = (next, said) => change({ ...plain(next), said });
  const commit = (next, said, from = now.current) => {
    if (same(plain(next), plain(from))) return show(next);
    setPast((x) => [...x, from]);
    show(next);
    setMenu(null);
    tell(next, said);
  };
  // After a save, or if the page was loaded anew, the fields can have other values.
  const given = JSON.stringify({ steps: value.steps, then: value.then, returns: value.returns });
  useEffect(() => {
    if (same(plain(now.current), JSON.parse(given))) return;
    show({ ...value, steps: value.steps.map(made) });
    setPast([]);
  }, [given]);

  const placeOf = (id) => now.current.steps.findIndex((x) => x.id === id);
  const next = useRef(null); // What gets the focus once it's drawn.
  const focus = (id) => (next.current = id ? `[data-id="${id}"]` : ".plus");
  useEffect(() => {
    const element = next.current && canvas.current.querySelector(next.current);
    if (!element) return;
    next.current = null;
    element.focus({ preventScroll: true });
  }, [nodes]);
  const moved = (flow, id, to) => {
    const steps = [...flow.steps], from = steps.findIndex((x) => x.id === id);
    steps.splice(to, 0, steps.splice(from, 1)[0]);
    return { ...flow, steps };
  };
  const move = (id, by) => {
    const from = placeOf(id), to = within(from + by, now.current.steps.length - 1);
    commit(moved(now.current, id, to), `${now.current.steps[from].role} is now step ${to + 1} of ${now.current.steps.length}`);
  };
  const insert = (role, i) => {
    const step = made(role), steps = [...now.current.steps];
    steps.splice(i, 0, step);
    commit({ ...now.current, steps }, `${role} is step ${i + 1} of ${steps.length}`);
    setChosen(step.id);
    focus(step.id);
  };
  const remove = (id) => {
    const i = placeOf(id);
    if (i < 0) return;
    const { role } = now.current.steps[i], steps = now.current.steps.filter((x) => x.id !== id);
    // Without the step, nobody sees any more that its way back was changed, also for other workflows.
    const returns = steps.some((x) => x.role === role) || !(role in info.was) ? now.current.returns : { ...now.current.returns, [role]: info.was[role] };
    commit({ ...now.current, steps, returns }, `${role} is out. ${steps.length} left`);
    setChosen(null);
    focus(steps[Math.min(i, steps.length - 1)]?.id);
  };
  const follow = (then) => commit({ ...now.current, then }, "");
  const sendBack = (role, to) => commit({ ...now.current, returns: { ...now.current.returns, [role]: to } }, `${role} sends the card back to ${to}`);
  const undo = () => {
    const last = past.at(-1);
    setPast(past.slice(0, -1));
    show(last);
    setChosen(null);
    tell(last, "Undone");
  };

  const { steps, returns } = flow, off = value.reviews === "0";
  useEffect(() => {
    setNodes((old) => {
      const was = Object.fromEntries(old.map((x) => [x.id, x]));
      const put = (id, y, node) => ({ ...was[id], id, position: dragged.current === id && was[id] ? was[id].position : { x: 0, y }, ...node });
      const still = { draggable: false, selectable: false, focusable: false, data: {} };
      const drawn = steps.map((step, i) => {
        const role = info.roles.find((x) => x.name === step.role), back = returns[step.role], lost = target(flow, i) === -1;
        const about = lost ? `check, but ${back} isn't an earlier step` : back ? (off ? "check, doesn't run with 0 rounds" : `check, back to ${back}`) : role?.talks ? "may ask you" : role?.waits ? "can wait for other cards" : "works";
        const look = `${back ? "check" : ""} ${back && off ? "off" : ""} ${lost ? "lost" : ""}`;
        return put(step.id, top(i + (slot && i >= slot.i ? 1 : 0)), { type: "step", selected: step.id === chosen, ariaLabel: `Step ${i + 1}: ${step.role}, ${about}`, data: { role: step.role, about, look, checks: checksOf(flow, i).length } });
      });
      return [
        put("start", 0, { ...still, type: "start" }),
        ...drawn,
        put("yes", top(steps.length + (slot ? 1 : 0)), { ...still, type: "yes" }),
        ...(slot ? [put("slot", top(slot.i), { ...still, type: "slot", data: slot })] : []),
      ];
    });
  }, [flow, chosen, slot, off]);

  const ids = ["start", ...steps.map((x) => x.id), "yes"];
  const edges = [
    ...ids.slice(1).map((id, i) => ({ id: `${ids[i]}-${id}`, source: ids[i], target: id, sourceHandle: "out", targetHandle: "in", type: "line", data: { i }, markerEnd: arrow("var(--muted)"), selectable: false, focusable: false, reconnectable: false })),
    ...steps.flatMap((step, i) => {
      const to = target(flow, i);
      if (to === null || to < 0) return [];
      return [{ id: `back-${step.id}`, source: step.id, target: steps[to].id, sourceHandle: "back-out", targetHandle: `back-in-${checksOf(flow, to).indexOf(i)}`, type: "back", className: "way-back", focusable: false, reconnectable: info.flow ? "target" : false, data: { span: i - to, off, on: step.id === chosen }, markerEnd: arrow("var(--accent)") }];
    }),
  ];

  // The dashed arrows need room at the side, which only counts where it's narrow.
  const spans = steps.map((_, i) => i - (target(flow, i) ?? i)), room = 20 + 24 * Math.max(0, ...spans);
  const crowded = steps.some((_, i) => checksOf(flow, i).length > 1);
  const roomNow = useRef(room);
  roomNow.current = room;
  const fit = () => setTimeout(() => fitView({ padding: { top: "14px", bottom: "14px", left: "14px", right: `${roomNow.current}px` }, maxZoom: 1 }), 60);
  useEffect(() => void fit(), [steps.length, room]);
  useEffect(() => {
    const observer = new ResizeObserver(fit);
    observer.observe(canvas.current);
    return () => observer.disconnect();
  }, []);

  const earlier = ({ source, target }) => placeOf(target) >= 0 && placeOf(target) < placeOf(source);
  const lost = steps.findIndex((_, i) => target(flow, i) === -1);
  const at = steps.findIndex((x) => x.id === chosen), step = steps[at];
  const others = step ? Object.keys(info.flows).filter((x) => x !== info.flow && info.flows[x].includes(step.role)) : [];
  const keys = (event) => {
    if (event.key === "Escape") return setMenu(null);
    const id = event.target.classList?.contains("react-flow__node-step") && event.target.dataset.id;
    const by = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    if ((event.key === "Delete" || event.key === "Backspace") && (id || chosen) && !event.target.closest("select, input")) {
      event.preventDefault();
      return remove(id || chosen);
    }
    if (!id || !(by || event.key === "Enter" || event.key === " ")) return;
    event.preventDefault();
    event.stopPropagation();
    setChosen(id);
    if (by) move(id, by);
  };
  const touch = matchMedia("(pointer: coarse)").matches; // There, a finger on the empty part scrolls the page.

  return (
    <Shared.Provider value={{ info, flow, menu, setMenu, insert, remove, follow }}>
      <div className="work">
        <div className="palette">
          <h2>Drag a role into the diagram</h2>
          {info.roles.map((role) => (
            <div key={role.name} className="chip" draggable onDragEnd={() => ((picked.current = null), setSlot(null))} onDragStart={(event) => {
              picked.current = role.name;
              event.dataTransfer.setData("text/plain", role.name);
              event.dataTransfer.effectAllowed = "copy";
            }}>
              {role.name}
              <small>{returns[role.name] ? "check" : "works"}</small>
            </div>
          ))}
        </div>
        <div className="canvas" ref={canvas} style={{ height: Math.max(540, top(steps.length) + END + 50) }} onKeyDownCapture={keys}
          onDragOver={(event) => {
            if (!picked.current) return;
            event.preventDefault();
            const y = screenToFlowPosition({ x: event.clientX, y: event.clientY }).y;
            const i = within(Math.round((y - START - GAP / 2) / STEP), steps.length);
            setMenu(null);
            if (slot?.i !== i) setSlot({ i, role: picked.current });
          }}
          onDragLeave={(event) => event.currentTarget.contains(event.relatedTarget) || setSlot(null)}
          onDrop={(event) => {
            event.preventDefault();
            if (picked.current) insert(picked.current, slot?.i ?? steps.length);
            picked.current = null;
            setSlot(null);
          }}>
          <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes} onNodesChange={onNodesChange}
            minZoom={0.3} maxZoom={1.6} zoomOnScroll={false} zoomOnDoubleClick={false} zoomOnPinch={!touch} panOnDrag={!touch} preventScrolling={false}
            elevateNodesOnSelect={false} elevateEdgesOnSelect={false} connectionRadius={60} reconnectRadius={crowded ? 10 : 16} deleteKeyCode={null}
            onNodeClick={(_, node) => node.type === "step" && setChosen(node.id)}
            onPaneClick={() => (setChosen(null), setMenu(null))}
            onNodeDragStart={(_, node) => {
              dragged.current = node.id;
              before.current = now.current;
              setChosen(node.id);
              setMenu(null);
            }}
            onNodeDrag={(_, node) => {
              const to = within(Math.round((node.position.y - START - GAP) / STEP), now.current.steps.length - 1);
              if (to !== placeOf(node.id)) show(moved(now.current, node.id, to));
            }}
            onNodeDragStop={(_, node) => {
              dragged.current = null;
              commit({ ...now.current }, `${node.data.role} is now step ${placeOf(node.id) + 1} of ${now.current.steps.length}`, before.current);
            }}
            isValidConnection={earlier}
            onReconnect={(_, to) => {
              if (!earlier(to)) return;
              sendBack(steps[placeOf(to.source)].role, steps[placeOf(to.target)].role);
              setChosen(to.source);
            }}>
            <Background gap={18} color="var(--line)" />
            {!touch && <Controls showInteractive={false} />}
          </ReactFlow>
        </div>
        <div className="about">
          <Button className="undo" disabled={!past.length} onClick={undo}>Undo</Button>
          {lost >= 0 && <p className="error">{steps[lost].role} sends the card back to {returns[steps[lost].role]}, which isn't an earlier step. If it finds something, the card stops and waits for you.</p>}
          {step ? (
            <>
              <h3>{step.role}</h3>
              <p>Step {at + 1} of {steps.length}. <a href={`/settings/role?name=${encodeURIComponent(step.role)}`}>Edit the role</a></p>
              {returns[step.role] && info.flow && (
                <>
                  <label>Sends the card back to
                    <select value={returns[step.role]} onChange={(event) => sendBack(step.role, event.target.value)}>
                      {[...new Set([returns[step.role], ...rolesOf(flow).slice(0, at)])].filter((x) => x !== step.role).map((x) => <option key={x}>{x}</option>)}
                    </select>
                  </label>
                  <p>{others.length ? `This belongs to the role, so it also changes ${others.join(", ")}.` : "No other workflow uses this role."}</p>
                </>
              )}
              <div className="acts">
                <Button disabled={at === 0} onClick={() => move(step.id, -1)}>↑ Earlier</Button>
                <Button disabled={at === steps.length - 1} onClick={() => move(step.id, 1)}>↓ Later</Button>
                <Button onClick={() => remove(step.id)}>Take out</Button>
              </div>
            </>
          ) : (
            <>
              <p>Drag a step to move it, or click it to see more. Use + to add one there.</p>
              <p>A dashed arrow shows where a check sends the card back if it finds something.{info.flow && " Drag its tip to another step to change that."}</p>
            </>
          )}
        </div>
      </div>
    </Shared.Provider>
  );
}

let root = null, place = null;
window.t3rigDiagram = (element, info, value, change) => {
  if (place !== element) {
    root?.unmount();
    root = createRoot(element);
    place = element;
  }
  root.render(<ReactFlowProvider><Diagram info={info} value={value} change={change} /></ReactFlowProvider>);
};
