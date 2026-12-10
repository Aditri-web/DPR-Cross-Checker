export type Severity = "Critical" | "Major" | "Minor" | "Advisory";
export type ObservationStatus = "Open" | "Accepted" | "Rejected" | "Edited" | "Resolved";
export type Confidence = "High" | "Medium" | "Low";

export interface EvidenceItem {
  file: string;
  page: number;
  table_ref: string;
  value: string;
  bbox?: number[] | null;
}

export interface Observation {
  id: string;
  project_id: string;
  rule_id: string;
  severity: Severity;
  category: string;
  location: string;
  summary: string;
  evidence_a: EvidenceItem;
  evidence_b?: EvidenceItem | null;
  requirement: {
    rule_id: string;
    type: string;
    citation: string;
  };
  suggested_action: string;
  confidence: Confidence;
  status: ObservationStatus;
  label: string;
}

export interface DocumentItem {
  id: string;
  project_id: string;
  name: string;
  type: string;
  version: string;
  pages: number;
  has_text_layer: boolean;
}

export interface ScheduleRow {
  id: string;
  serial_no?: number | null;
  ch_from_raw: string;
  ch_to_raw: string;
  ch_from_m: number;
  ch_to_m: number;
  length_m: number;
  code_raw: string;
  code_norm: string;
  description_raw: string;
  confidence: number;
}

export interface BoqItem {
  id: string;
  section: string;
  item_code: string;
  description_raw: string;
  unit: string;
  quantity: number;
  rate: number;
  amount: number;
  confidence: number;
}
