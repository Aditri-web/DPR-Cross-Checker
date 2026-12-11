import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FileText,
  Info,
  LayoutDashboard,
  ListChecks,
  Map as MapIcon,
  Play,
  Table2,
  Upload,
  XCircle,
} from "lucide-react";
import {
  getBoqItems,
  getDocuments,
  getObservations,
  getScheduleRows,
  postDecision,
  runChecks,
  uploadProjectPdf,
} from "./api";
import { BoqItem, DocumentItem, Observation, ScheduleRow, Severity } from "./types";

type NavTab = "overview" | "documents" | "register" | "observations" | "detail" | "corridor";

const PROJECT_ID = "proj-1";

const SEVERITY_ORDER: Record<Severity, number> = {
  Critical: 0,
  Major: 1,
  Minor: 2,
  Advisory: 3,
};

const DEMO_OBSERVATIONS: Observation[] = [
  {
    id: "OBS-0001",
    project_id: PROJECT_ID,
    rule_id: "SCH-001",
    severity: "Major",
    category: "schedule_integrity",
    location: "TCS-7A, Ch 120+000 to 120+500",
    summary: "Stated length 400 m differs from chainage difference 500 m (from 120+000 to 120+500).",
    evidence_a: { file: "TCS_Schedule.pdf", page: 1, table_ref: "Table 1, Row 1", value: "Stated length: 400 m" },
    evidence_b: { file: "TCS_Schedule.pdf", page: 1, table_ref: "Table 1, Row 1", value: "Computed (To - From): 500 m" },
    requirement: { rule_id: "SCH-001", type: "internal_check", citation: "Arithmetic consistency of the schedule" },
    suggested_action: "Confirm the correct chainages or length and update the schedule.",
    confidence: "High",
    status: "Open",
    label: "Machine-generated, for officer review",
  },
  {
    id: "OBS-0002",
    project_id: PROJECT_ID,
    rule_id: "SCH-002",
    severity: "Major",
    category: "schedule_integrity",
    location: "Ch 120+500 to 120+600",
    summary: "Chainage gap of 100 m between row ending at 120+500 and next row starting at 120+600.",
    evidence_a: { file: "TCS_Schedule.pdf", page: 1, table_ref: "Table 1, Row 1", value: "Row 1 ends at 120+500" },
    evidence_b: { file: "TCS_Schedule.pdf", page: 1, table_ref: "Table 1, Row 2", value: "Row 2 starts at 120+600" },
    requirement: { rule_id: "SCH-002", type: "internal_check", citation: "Chainage continuity between consecutive schedule rows" },
    suggested_action: "Verify and close the chainage gap or overlap between consecutive rows.",
    confidence: "High",
    status: "Open",
    label: "Machine-generated, for officer review",
  },
  {
    id: "OBS-0003",
    project_id: PROJECT_ID,
    rule_id: "BOQ-001",
    severity: "Critical",
    category: "boq",
    location: "BOQ Item 1.01",
    summary: "BOQ item 1.01: quantity (10) x rate (500) = 5000, which differs from stated amount (5500).",
    evidence_a: { file: "BOQ.pdf", page: 2, table_ref: "BOQ Sec 1, Item 1", value: "Stated amount: 5500" },
    evidence_b: { file: "BOQ.pdf", page: 2, table_ref: "BOQ Sec 1, Item 1", value: "Computed (10 x 500): 5000" },
    requirement: { rule_id: "BOQ-001", type: "internal_check", citation: "BOQ line-item arithmetic consistency" },
    suggested_action: "Recalculate and correct the line-item amount in the BOQ.",
    confidence: "High",
    status: "Open",
    label: "Machine-generated, for officer review",
  },
];

function SeverityBadge({ severity }: { severity: Severity }) {
  const Icon =
    severity === "Critical"
      ? XCircle
      : severity === "Major"
      ? AlertTriangle
      : Info;
  return (
    <span className={`badge sev-${severity}`}>
      <Icon size={12} />
      {severity}
    </span>
  );
}

export default function App() {
  const [tab, setTab] = useState<NavTab>("overview");
  const [observations, setObservations] = useState<Observation[]>(DEMO_OBSERVATIONS);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [scheduleRows, setScheduleRows] = useState<ScheduleRow[]>([]);
  const [boqItems, setBoqItems] = useState<BoqItem[]>([]);
  const [selectedObsId, setSelectedObsId] = useState<string>(DEMO_OBSERVATIONS[0].id);
  const [evidenceTab, setEvidenceTab] = useState<"a" | "b">("a");
  const [sevFilter, setSevFilter] = useState<string>("ALL");
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [rejectReason, setRejectReason] = useState<string>("not_an_issue");
  const [showRejectBox, setShowRejectBox] = useState(false);
  const [backendOnline, setBackendOnline] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState<{ message: string; type: "success" | "warning" } | null>(null);
  const [registerTab, setRegisterTab] = useState<"schedule" | "boq">("schedule");
  const [fileInput, setFileInput] = useState<HTMLInputElement | null>(null);

  const fetchObservations = async (projectId: string) => {
    const obs = await getObservations(projectId);
    setObservations(obs);
    if (obs.length > 0) {
      setSelectedObsId(obs[0].id);
    }
  };

  const loadAll = async () => {
    setLoading(true);
    setError(null);
    try {
      await Promise.allSettled([
        fetchObservations(PROJECT_ID),
        getDocuments(PROJECT_ID).then(setDocuments),
        getScheduleRows(PROJECT_ID).then(setScheduleRows),
        getBoqItems(PROJECT_ID).then(setBoqItems),
      ]);
      setBackendOnline(true);
    } catch (err) {
      setBackendOnline(false);
      setError(err instanceof Error ? err.message : "Failed to load data from backend.");
    } finally {
      setLoading(false);
    }
  };

  const handleUpload = async (file: File) => {
    setUploading(true);
    setError(null);
    setUploadStatus(null);
    try {
      const result = await uploadProjectPdf(PROJECT_ID, file);
      setUploading(false);
      if (result.warning) {
        setUploadStatus({ message: result.message, type: "warning" });
      } else {
        setUploadStatus({ message: result.message, type: "success" });
      }
      await loadAll();
    } catch (err) {
      setUploading(false);
      setUploadStatus(null);
      setError(err instanceof Error ? err.message : "Upload failed.");
    }
  };

  const openFilePicker = () => {
    fileInput?.click();
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const sortedObservations = useMemo(() => {
    return [...observations]
      .filter((o) => (sevFilter === "ALL" ? true : o.severity === sevFilter))
      .filter((o) => (statusFilter === "ALL" ? true : o.status === statusFilter))
      .sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]);
  }, [observations, sevFilter, statusFilter]);

  const counts = useMemo(() => {
    const c = { Critical: 0, Major: 0, Minor: 0, Advisory: 0, Open: 0, Reviewed: 0 };
    for (const o of observations) {
      c[o.severity] += 1;
      if (o.status === "Open") c.Open += 1;
      else c.Reviewed += 1;
    }
    return c;
  }, [observations]);

  const selectedObs =
    observations.find((o) => o.id === selectedObsId) ?? sortedObservations[0] ?? null;

  const handleDecision = async (action: "accept" | "reject") => {
    if (!selectedObs) return;
    const newStatus = action === "accept" ? "Accepted" : "Rejected";
    setObservations((prev) =>
      prev.map((o) => (o.id === selectedObs.id ? { ...o, status: newStatus } : o))
    );
    setShowRejectBox(false);
    if (backendOnline) {
      await postDecision(selectedObs.id, {
        action,
        reason: action === "reject" ? rejectReason : "",
      });
    }
  };

  const handleRunChecks = async () => {
    if (!backendOnline) return;
    await runChecks(PROJECT_ID);
    await loadAll();
  };

  const openDetail = (id: string) => {
    setSelectedObsId(id);
    setEvidenceTab("a");
    setShowRejectBox(false);
    setTab("detail");
  };

  const currentIdx = sortedObservations.findIndex((o) => o.id === selectedObs?.id);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <h1>DPR Cross-Checker</h1>
          <span>NHAI Hackathon 8.0</span>
        </div>
        <button className={`nav-btn ${tab === "overview" ? "active" : ""}`} onClick={() => setTab("overview")}>
          <LayoutDashboard size={16} /> Overview
        </button>
        <button className={`nav-btn ${tab === "observations" || tab === "detail" ? "active" : ""}`} onClick={() => setTab("observations")}>
          <ListChecks size={16} /> Observations ({observations.length})
        </button>
        <button className={`nav-btn ${tab === "corridor" ? "active" : ""}`} onClick={() => setTab("corridor")}>
          <MapIcon size={16} /> Corridor Map
        </button>
        <button className={`nav-btn ${tab === "register" ? "active" : ""}`} onClick={() => setTab("register")}>
          <Table2 size={16} /> Register
        </button>
        <button className={`nav-btn ${tab === "documents" ? "active" : ""}`} onClick={() => setTab("documents")}>
          <FileText size={16} /> Documents
        </button>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div>
            <strong>Project: {PROJECT_ID}</strong>
            <span style={{ marginLeft: 12, fontSize: 12, color: "var(--muted)" }}>
              {loading
                ? "Loading…"
                : backendOnline
                ? "Connected to FastAPI"
                : "Demo mode (start FastAPI on :8000 for live DB)"}
            </span>
            {error && (
              <span style={{ marginLeft: 10, fontSize: 12, color: "var(--crit)" }}>
                <AlertTriangle size={12} /> {error}
              </span>
            )}
            {uploadStatus && (
              <span
                style={{
                  marginLeft: 10,
                  fontSize: 12,
                  color: uploadStatus.type === "success" ? "var(--adv)" : "var(--min)",
                }}
              >
                <Info size={12} /> {uploadStatus.message}
                <button
                  onClick={() => setUploadStatus(null)}
                  style={{ marginLeft: 6, background: "none", border: "none", cursor: "pointer", fontSize: 12 }}
                >
                  ✕
                </button>
              </span>
            )}
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn" onClick={handleRunChecks} disabled={!backendOnline}>
              <Play size={14} /> Run Checks
            </button>
            <a
              className="btn"
              href={`/projects/${PROJECT_ID}/report.pdf`}
              download={`${PROJECT_ID}_audit_report.pdf`}
              style={{ textDecoration: "none" }}
            >
              Export PDF Report
            </a>
            <button
              className="btn"
              onClick={openFilePicker}
              disabled={uploading || !backendOnline}
              title="Upload a DPR document: TCS schedule, drawings, report or cost estimate"
            >
              {uploading ? (
                <>
                  <Upload size={14} style={{ animation: "spin 1s linear infinite" }} /> Uploading…
                </>
              ) : (
                <>
                  <Upload size={14} /> Upload Document
                </>
              )}
            </button>
            <input
              ref={setFileInput}
              type="file"
              accept=".pdf,application/pdf,.xlsx,.xlsm,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              style={{ display: "none" }}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void handleUpload(file);
                // Reset so re-selecting the same file fires onChange again.
                e.target.value = "";
              }}
            />
            <button
              className="btn btn-primary"
              onClick={() => {
                if (sortedObservations[0]) openDetail(sortedObservations[0].id);
              }}
            >
              Start Review
            </button>
          </div>
        </header>

        <main className="content">
          {tab === "overview" && (
            <div>
              <div className="tiles">
                <div className="tile">
                  <div className="tile-label">Critical</div>
                  <div className="tile-value" style={{ color: "var(--crit)" }}>{counts.Critical}</div>
                </div>
                <div className="tile">
                  <div className="tile-label">Major</div>
                  <div className="tile-value" style={{ color: "var(--maj)" }}>{counts.Major}</div>
                </div>
                <div className="tile">
                  <div className="tile-label">Minor</div>
                  <div className="tile-value" style={{ color: "var(--min)" }}>{counts.Minor}</div>
                </div>
                <div className="tile">
                  <div className="tile-label">Advisory</div>
                  <div className="tile-value" style={{ color: "var(--adv)" }}>{counts.Advisory}</div>
                </div>
                <div className="tile">
                  <div className="tile-label">Open / Reviewed</div>
                  <div className="tile-value">{counts.Open} / {counts.Reviewed}</div>
                </div>
              </div>

              <div className="card">
                <h3 style={{ marginTop: 0 }}>Priority Observations</h3>
                <table>
                  <thead>
                    <tr>
                      <th>ID</th>
                      <th>Severity</th>
                      <th>Category</th>
                      <th>Location</th>
                      <th>Summary</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedObservations.slice(0, 5).map((obs) => (
                      <tr key={obs.id} className="clickable" onClick={() => openDetail(obs.id)}>
                        <td className="mono">{obs.id}</td>
                        <td><SeverityBadge severity={obs.severity} /></td>
                        <td>{obs.category}</td>
                        <td className="mono">{obs.location}</td>
                        <td>{obs.summary}</td>
                        <td>{obs.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "observations" && (
            <div className="card">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
                <h3 style={{ margin: 0 }}>Observations List</h3>
                <div style={{ display: "flex", gap: 8 }}>
                  <select value={sevFilter} onChange={(e) => setSevFilter(e.target.value)}>
                    <option value="ALL">All Severities</option>
                    <option value="Critical">Critical</option>
                    <option value="Major">Major</option>
                    <option value="Minor">Minor</option>
                    <option value="Advisory">Advisory</option>
                  </select>
                  <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                    <option value="ALL">All Statuses</option>
                    <option value="Open">Open</option>
                    <option value="Accepted">Accepted</option>
                    <option value="Rejected">Rejected</option>
                  </select>
                </div>
              </div>
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Severity</th>
                    <th>Rule</th>
                    <th>Location</th>
                    <th>Summary</th>
                    <th>Confidence</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedObservations.map((obs) => (
                    <tr key={obs.id} className="clickable" onClick={() => openDetail(obs.id)}>
                      <td className="mono">{obs.id}</td>
                      <td><SeverityBadge severity={obs.severity} /></td>
                      <td className="mono">{obs.rule_id}</td>
                      <td className="mono">{obs.location}</td>
                      <td>{obs.summary}</td>
                      <td>{obs.confidence}</td>
                      <td>{obs.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {tab === "detail" && selectedObs && (
            <div>
              <div className="card" style={{ marginBottom: 12, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div>
                  <span className="mono" style={{ fontWeight: 700, marginRight: 10 }}>{selectedObs.id}</span>
                  <SeverityBadge severity={selectedObs.severity} />
                  <span style={{ marginLeft: 10, fontSize: 13, color: "var(--muted)" }}>{selectedObs.category}</span>
                  <span className="mono" style={{ marginLeft: 12, fontSize: 13 }}>{selectedObs.location}</span>
                  <div style={{ marginTop: 6 }}>
                    <span className="machine-label">{selectedObs.label}</span>
                  </div>
                </div>
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    className="btn"
                    disabled={currentIdx <= 0}
                    onClick={() => openDetail(sortedObservations[currentIdx - 1].id)}
                  >
                    <ChevronLeft size={14} /> Prev
                  </button>
                  <button
                    className="btn"
                    disabled={currentIdx < 0 || currentIdx >= sortedObservations.length - 1}
                    onClick={() => openDetail(sortedObservations[currentIdx + 1].id)}
                  >
                    Next <ChevronRight size={14} />
                  </button>
                </div>
              </div>

              <div className="split-view">
                <div className="card">
                  <h4 style={{ marginTop: 0 }}>Finding</h4>
                  <p>{selectedObs.summary}</p>

                  <h4>Evidence A</h4>
                  <div style={{ padding: 10, background: "#f8fafc", borderRadius: 6, marginBottom: 10, fontSize: 13 }}>
                    <div><strong>{selectedObs.evidence_a.file}</strong> — Page {selectedObs.evidence_a.page} ({selectedObs.evidence_a.table_ref})</div>
                    <div className="mono" style={{ marginTop: 4 }}>{selectedObs.evidence_a.value}</div>
                  </div>

                  {selectedObs.evidence_b && (
                    <>
                      <h4>Evidence B</h4>
                      <div style={{ padding: 10, background: "#f8fafc", borderRadius: 6, marginBottom: 10, fontSize: 13 }}>
                        <div><strong>{selectedObs.evidence_b.file}</strong> — Page {selectedObs.evidence_b.page} ({selectedObs.evidence_b.table_ref})</div>
                        <div className="mono" style={{ marginTop: 4 }}>{selectedObs.evidence_b.value}</div>
                      </div>
                    </>
                  )}

                  <h4>Requirement</h4>
                  <p style={{ fontSize: 13 }}>
                    <span className="mono">{selectedObs.requirement.rule_id}</span> ({selectedObs.requirement.type}): {selectedObs.requirement.citation}
                  </p>

                  <h4>Suggested Action</h4>
                  <p style={{ fontSize: 13 }}>{selectedObs.suggested_action}</p>

                  <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 14 }}>
                    Confidence: <strong>{selectedObs.confidence}</strong> | Status: <strong>{selectedObs.status}</strong>
                  </div>

                  <div style={{ display: "flex", gap: 8 }}>
                    <button className="btn btn-primary" onClick={() => handleDecision("accept")}>
                      <CheckCircle2 size={14} /> Accept
                    </button>
                    <button className="btn" onClick={() => setShowRejectBox((v) => !v)}>
                      <XCircle size={14} /> Reject
                    </button>
                  </div>

                  {showRejectBox && (
                    <div style={{ marginTop: 10, display: "flex", gap: 8 }}>
                      <select value={rejectReason} onChange={(e) => setRejectReason(e.target.value)}>
                        <option value="extraction_error">Extraction error</option>
                        <option value="not_an_issue">Not an issue</option>
                        <option value="already_addressed">Already addressed</option>
                        <option value="other">Other</option>
                      </select>
                      <button className="btn" onClick={() => handleDecision("reject")}>Confirm Reject</button>
                    </div>
                  )}
                </div>

                <div className="card">
                  <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
                    <button
                      className={`btn ${evidenceTab === "a" ? "btn-primary" : ""}`}
                      onClick={() => setEvidenceTab("a")}
                    >
                      Evidence A
                    </button>
                    {selectedObs.evidence_b && (
                      <button
                        className={`btn ${evidenceTab === "b" ? "btn-primary" : ""}`}
                        onClick={() => setEvidenceTab("b")}
                      >
                        Evidence B
                      </button>
                    )}
                  </div>
                  {(() => {
                    const ev = evidenceTab === "b" && selectedObs.evidence_b ? selectedObs.evidence_b : selectedObs.evidence_a;
                    return (
                      <div style={{ border: "1px dashed var(--border)", borderRadius: 6, padding: 24, background: "#f8fafc", minHeight: 280 }}>
                        <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 8 }}>
                          Source Viewer — {ev.file} (Page {ev.page}, {ev.table_ref})
                        </div>
                        <div style={{ padding: 12, background: "#fef08a", border: "1px solid #eab308", borderRadius: 4 }} className="mono">
                          {ev.value}
                        </div>
                      </div>
                    );
                  })()}
                </div>
              </div>
            </div>
          )}

          {tab === "corridor" && (
            <div className="card">
              <h3 style={{ marginTop: 0 }}>Corridor Strip Map</h3>
              <p style={{ fontSize: 13, color: "var(--muted)" }}>
                Observations plotted along project chainage. Click any marker to inspect.
              </p>
              <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 16 }}>
                {sortedObservations.map((obs) => (
                  <div
                    key={obs.id}
                    onClick={() => openDetail(obs.id)}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 12,
                      padding: "8px 12px",
                      border: "1px solid var(--border)",
                      borderRadius: 6,
                      cursor: "pointer",
                    }}
                  >
                    <SeverityBadge severity={obs.severity} />
                    <span className="mono" style={{ minWidth: 210 }}>{obs.location}</span>
                    <span style={{ fontSize: 13 }}>{obs.summary}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === "register" && (
            <div className="card">
              <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
                <button className={`btn ${registerTab === "schedule" ? "btn-primary" : ""}`} onClick={() => setRegisterTab("schedule")}>
                  Schedule Rows ({scheduleRows.length})
                </button>
                <button className={`btn ${registerTab === "boq" ? "btn-primary" : ""}`} onClick={() => setRegisterTab("boq")}>
                  BOQ Items ({boqItems.length})
                </button>
              </div>
              {registerTab === "schedule" ? (
                <table>
                  <thead>
                    <tr>
                      <th>From</th>
                      <th>To</th>
                      <th>Length (m)</th>
                      <th>Code</th>
                      <th>Description</th>
                    </tr>
                  </thead>
                  <tbody>
                    {scheduleRows.length === 0 ? (
                      <tr><td colSpan={5} style={{ color: "var(--muted)" }}>No schedule rows loaded from backend yet.</td></tr>
                    ) : (
                      scheduleRows.map((r) => (
                        <tr key={r.id}>
                          <td className="mono">{r.ch_from_raw}</td>
                          <td className="mono">{r.ch_to_raw}</td>
                          <td className="mono">{r.length_m}</td>
                          <td className="mono">{r.code_raw}</td>
                          <td>{r.description_raw}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              ) : (
                <table>
                  <thead>
                    <tr>
                      <th>Code</th>
                      <th>Description</th>
                      <th>Unit</th>
                      <th>Qty</th>
                      <th>Rate</th>
                      <th>Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {boqItems.length === 0 ? (
                      <tr><td colSpan={6} style={{ color: "var(--muted)" }}>No BOQ items loaded from backend yet.</td></tr>
                    ) : (
                      boqItems.map((b) => (
                        <tr key={b.id}>
                          <td className="mono">{b.item_code}</td>
                          <td>{b.description_raw}</td>
                          <td>{b.unit}</td>
                          <td className="mono">{b.quantity}</td>
                          <td className="mono">{b.rate}</td>
                          <td className="mono">{b.amount}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {tab === "documents" && (
            <div className="card">
              <h3 style={{ marginTop: 0 }}>Documents & Extraction Status</h3>
              <table>
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Type</th>
                    <th>Version</th>
                    <th>Pages</th>
                    <th>Text Layer</th>
                  </tr>
                </thead>
                <tbody>
                  {documents.length === 0 ? (
                    <tr><td colSpan={5} style={{ color: "var(--muted)" }}>No documents loaded from backend yet.</td></tr>
                  ) : (
                    documents.map((d) => (
                      <tr key={d.id}>
                        <td>{d.name}</td>
                        <td>{d.type}</td>
                        <td>{d.version}</td>
                        <td>{d.pages}</td>
                        <td>{d.has_text_layer ? "Digital" : "Scanned"}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
