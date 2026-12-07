/** company = akun perusahaan (mendaftar sendiri); admin = peninjau; superadmin = pengelola sistem (dibuat lewat CLI). */
export type Role = "company" | "admin" | "superadmin";

/** Status kebutuhan dokumen per perusahaan (diatur superadmin). */
export type ReqStatus = "required" | "optional" | "not_applicable";

export interface User {
  id: number;
  name: string;
  email: string;
  role: Role;
  is_active: boolean;
  company_id: number | null;
  avatar?: string | null;
}

export interface CompanyBrief {
  id: number;
  name: string;
  city: string | null;
  province: string | null;
  sector: string | null;
}

/** Baris portofolio admin: status terkini setiap perusahaan yang ditinjau. */
export interface AdminCompanyRow extends CompanyBrief {
  assigned_at: string | null;
  period: { id: number; year: number; status: Period["status"]; version: number } | null;
  waiting_review: number;
  documents: number;
  draft_factors: number;
  total_t: number | null;
  calc_version: number | null;
  last_activity: string | null;
}

export interface QueueItem {
  id: number;
  company_id: number;
  company: string;
  period_id: number;
  year: number;
  original_name: string;
  type_code: string | null;
  doc_number: string | null;
  submitted_at: string | null;
}

export interface Reviewer {
  name: string;
  email: string;
  assigned_at: string | null;
}

export interface Company {
  id: number;
  name: string;
  legal_id: string | null;
  sector: string;
  address: string | null;
  province: string | null;
  city: string | null;
  postal_code: string | null;
  phone: string | null;
  /** Registrasi operator CBAM (Reg. 2023/956 Pasal 10(2)(a),(c)). */
  main_activity: string | null;
  parent_company: string | null;
  parent_legal_id: string | null;
  gwp_set: "AR5" | "AR6";
  allocation_method: "economic" | "mass";
  grid_system: "jamali" | "sumatera" | "kalimantan" | "sulawesi" | "lainnya";
  pome_treatment: "open" | "biogas";
  created_at: string;
}

export interface Period {
  id: number;
  year: number;
  status: "open" | "calculated" | "locked";
  version: number;
  locked_at: string | null;
}

export interface Session {
  access_token: string;
  user: User;
  company: Company | null;
  periods: Period[];
  companies: CompanyBrief[];
}

export interface Facility {
  id: number;
  name: string;
  type: "kebun" | "pabrik" | "gudang";
  area_ha: string | null;
  capacity_tph: string | null;
  soil_type: "mineral" | "gambut" | "campuran" | null;
  address: string | null;
  /** Koordinat instalasi, 6 desimal (Reg. 2023/956 Pasal 10(2)(b)). */
  latitude: string | null;
  longitude: string | null;
}

export interface Product {
  id: number;
  code: string;
  name: string;
  cn_code: string | null;
  price_per_kg: string;
}

export interface Requirement {
  code: string;
  no: number;
  name: string;
  required: boolean;
  status: ReqStatus;
  status_reason: string | null;
  status_source: string;
  status_set_by: string | null;
  status_set_at: string | null;
  excluded: boolean;
  builtin: boolean;
  has_default: boolean;
  can_exclude: boolean;
  scope12: boolean;
  exception_pending?: boolean;
  scope: string;
  description: string;
  fields: string[];
  total: number;
  counted: number;
  pending: number;
  state: ReqState;
  rows?: number;
  progress?: number;
  items?: SubRequirement[];
}

export type ReqState = "complete" | "partial" | "default" | "in_review" | "missing" | "excluded";

export interface SubRequirement {
  key: string;
  label: string;
  hint: string;
  required: boolean;
  state: ReqState;
  detail: string;
}

export interface Issue {
  severity: "critical" | "warning" | "info";
  code: string;
  title: string;
  message: string;
  ref_type: string;
  ref_id: string | null;
}

export type DocStatus = "uploaded" | "processing" | "needs_review" | "validated" | "approved" | "rejected" | "failed";

export interface DocumentItem {
  id: number;
  period_id: number;
  type_code: string | null;
  original_name: string;
  mime: string | null;
  size_bytes: number;
  status: DocStatus;
  classify_confidence: number | null;
  extract_method: string | null;
  doc_number: string | null;
  supplier: string | null;
  doc_date: string | null;
  error: string | null;
  page_count?: number | null;
  extract_mode?: string | null;
  created_at: string;
  submitted_at?: string | null;
  reviewed_at?: string | null;
  review_note?: string | null;
}

/** Kotak sumber: x/y ternormalisasi (PDF/gambar) atau baris/kolom (teks/lembar). */
export type BBox =
  | { page: number; x0: number; y0: number; x1: number; y1: number }
  | { page: number; r0: number; r1: number; c0: number; c1: number };

export interface Alternative {
  value: string;
  unit: string;
  confidence: number;
  snippet: string | null;
  page: number | null;
  bbox: BBox | null;
  method: string | null;
}

export interface ExtractedField {
  id: number;
  item: number;
  key: string;
  label: string;
  value_text: string | null;
  value_num: string | null;
  unit: string | null;
  confidence: number;
  snippet: string | null;
  page: number | null;
  bbox: BBox | null;
  alternatives: Alternative[] | null;
  method: string | null;
  confirmed: boolean;
  source: "auto" | "manual";
}

export interface LayoutPage {
  n: number;
  kind: "pdf" | "image" | "text" | "sheet";
  w: number;
  h: number;
  ocr: boolean;
  name?: string;
  lines?: string[];
  rows?: string[][];
}

export interface DocumentDetail extends DocumentItem {
  fields: ExtractedField[];
  issues: Issue[];
  notes: string[] | null;
  layout: { method: string; pages: LayoutPage[] } | null;
  text_preview: string | null;
}

export interface ActivitySource {
  doc_id: number;
  doc_name: string;
  item: number;
  value: number;
  note: string;
}

export interface ActivityRow {
  category: string;
  metric: string;
  unit: string;
  value: number;
  sources: ActivitySource[];
}

export interface ActivityData {
  rows: ActivityRow[];
  defaults_used: Record<string, string>;
  summary: {
    ffb_processed_t: number; electricity_mwh: number; fuel_l: number; n_applied_t: number;
    pome_m3: number; peat_ha: number; transport_tkm: number; products: { code: string; tonnes: number }[];
  };
}

export interface DocTypeField {
  key: string;
  label: string;
  unit: string;
  kind: "number" | "text";
  required: boolean;
  default?: string | null;
}

export interface DocType {
  code: string;
  no: number;
  name: string;
  required: boolean;
  scope: string;
  description: string;
  fields: DocTypeField[];
}

export interface CalcLine {
  key: string;
  name: string;
  group: "direct" | "indirect" | "upstream";
  scope: string;
  activity: string;
  factor: string;
  formula: string;
  calc: string;
  value_t: number;
  source: "document" | "default";
}

export interface Allocation {
  code: string;
  name: string;
  tonnes: number;
  price: number;
  share: number;
  see_direct: number;
  see_indirect: number;
  see_total: number;
}

export interface Calculation {
  id: number;
  version: number;
  gwp_set: "AR5" | "AR6";
  allocation_method: "economic" | "mass";
  created_at: string | null;
  has_draft_factors: boolean;
  /** Data berubah setelah kalkulasi ini → angkanya kedaluwarsa (tidak berlaku untuk periode terkunci). */
  stale?: boolean;
  stale_since?: string | null;
  direct_t: number;
  indirect_t: number;
  upstream_t: number;
  total_t: number;
  biogenic_co2_t: number;
  electricity_sold_mwh: number;
  lines: CalcLine[];
  allocations: Allocation[];
  defaults_used: Record<string, string>;
  excluded?: ExcludedCategory[];
  cbam?: CbamResult | null;
}

/** Kategori "Tidak berlaku": dikeluarkan dari perhitungan dan dicantumkan di laporan. */
export interface ExcludedCategory {
  code: string;
  name: string;
  reason: string | null;
  set_by: string | null;
  set_at: string | null;
  source: string;
}

export interface Dashboard {
  period: { id: number; year: number; status: Period["status"] };
  requirements: Requirement[];
  complete_categories: number;
  document_status: Partial<Record<DocStatus, number>>;
  documents_total: number;
  issues: Issue[];
  calculation: null | {
    id: number;
    version: number;
    created_at: string | null;
    total_t: number;
    direct_t: number;
    indirect_t: number;
    upstream_t: number;
    has_draft_factors: boolean;
  /** Data berubah setelah kalkulasi ini → angkanya kedaluwarsa (tidak berlaku untuk periode terkunci). */
  stale?: boolean;
  stale_since?: string | null;
    lines: CalcLine[];
    allocations: Allocation[];
    /** Kalkulasi lama (sebelum fitur batas CBAM) tidak punya bagian ini. */
    cbam?: CbamResult | null;
  };
  activity: { user: string; summary: string; at: string | null }[];
  insights?: Insights;
  /** Langkah awal perusahaan baru. */
  setup?: { profile: boolean; documents: boolean; submitted: boolean; calculated: boolean };
}

export interface Factor {
  id: number;
  code: string;
  name: string;
  value: string;
  unit: string;
  source: string;
  status: "draft" | "approved";
  version: number;
  approved_at: string | null;
}

export interface Gate {
  key: string;
  name: string;
  ok: boolean;
  note: string;
}

export interface AuditEntry {
  id: number;
  user: string;
  action: string;
  entity: string;
  summary: string;
  reason: string | null;
  at: string | null;
}

export interface ExceptionRequest {
  id: number;
  company_id: number;
  company: string | null;
  type_code: string;
  type_name: string;
  requested_status: "optional" | "not_applicable";
  reason: string;
  status: "pending" | "approved" | "rejected";
  requested_by: string | null;
  created_at: string | null;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
}

/** Status kebutuhan efektif satu jenis dokumen untuk satu perusahaan. */
export interface CompanyRequirement {
  code: string;
  no: number;
  name: string;
  scope: string;
  status: ReqStatus;
  reason: string | null;
  source: string;
  set_by: string | null;
  set_at: string | null;
  default_status?: ReqStatus;
  overridden?: boolean;
  /** Nama profil bila status berasal dari profil kebutuhan. */
  source_profile?: string | null;
  description?: string;
  builtin: boolean;
  can_exclude: boolean;
  has_default: boolean;
  scope12: boolean;
  exception_pending: boolean;
}

/* ------------------------------------------------------------------ superadmin */
export interface SuperCompanyRow extends CompanyBrief {
  required: number;
  optional: number;
  not_applicable: number;
  overrides: number;
  pending_exceptions: number;
  reviewers: string[];
  period: { id: number; year: number; status: Period["status"]; version: number } | null;
}

export interface CatalogType {
  code: string;
  no: number;
  name: string;
  name_id: string;
  name_en: string | null;
  description: string;
  description_id: string;
  description_en: string | null;
  scope: string;
  default_status: ReqStatus;
  builtin: boolean;
  can_exclude: boolean;
  has_default: boolean;
  scope12: boolean;
  active: boolean;
  overrides: number;
}

export interface RequirementProfile {
  id: number;
  name: string;
  description: string | null;
  items: Record<string, ReqStatus>;
  created_at: string | null;
  updated_at: string | null;
}

export interface ProfileApplyResult {
  dry_run: boolean;
  needs_reason: boolean;
  companies: { company_id: number; company: string; changes: { code: string; name: string; before: ReqStatus; after: ReqStatus; scope12: boolean }[] }[];
}

export interface RequirementChangePreview {
  code: string;
  name: string;
  before: ReqStatus;
  after: ReqStatus;
  changed: boolean;
  valid: boolean;
  error: string | null;
  scope12: boolean;
  needs_reason: boolean;
  emission_excluded: boolean;
  emission_restored: boolean;
}

/** Dampak satu atau beberapa perubahan status (POST .../requirements/preview, tidak menyimpan). */
export interface RequirementPreview {
  changes: RequirementChangePreview[];
  valid: boolean;
  needs_reason: boolean;
  scope12_excluded: string[];
  open_periods: {
    id: number; year: number; status: Period["status"]; version: number;
    calc_version: number | null; calc_total_t: number | null; removed_t: number;
    gates_changed: { key: string; name: string; before: boolean; after: boolean; note_before: string; note_after: string }[];
    lines_removed: { key: string; name: string; value_t: number }[];
  }[];
  locked_periods: { id: number; year: number; version: number }[];
}

export interface CompanyRequirementsDetail {
  company: { id: number; name: string; city: string | null; province: string | null };
  requirements: CompanyRequirement[];
  exceptions: ExceptionRequest[];
  periods: Pick<Period, "id" | "year" | "status" | "version">[];
  /** Snapshot status saat periode dikunci (baca saja). */
  locked_periods: { id: number; year: number; version: number; locked_at: string | null; statuses: { code: string; name: string; status: ReqStatus; reason: string | null }[] }[];
}

/** Isi 409 saat status sudah diubah superadmin lain. */
export interface RequirementConflict {
  code: string;
  name: string;
  expected: ReqStatus;
  current: ReqStatus;
  set_by: string | null;
  set_at: string | null;
}

export interface AuditActor {
  id: number;
  name: string;
  role: Role;
}

export interface AdminAccount {
  id: number;
  name: string;
  email: string;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string | null;
  companies: { id: number; name: string }[];
}

export interface SuperAuditEntry {
  id: number;
  user: string;
  user_id: number | null;
  company_id: number | null;
  company: string | null;
  entity: string;
  entity_id: string | null;
  action: string;
  summary: string;
  reason: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  at: string | null;
}

/** Pernyataan Hasil Perhitungan Emisi Tertanam (GET /api/periods/{id}/statement). */
export interface StatementData {
  status: "final" | "draft";
  /** Alasan dokumen masih draf (periode belum dikunci, kalkulasi kedaluwarsa, faktor draf). */
  notes: string[];
  number: string;
  code: string | null;
  sha256: string | null;
  issued_at: string | null;
  generated_at: string;
  company: { name: string; legal_id: string | null; sector: string; address: string | null; city: string | null; province: string | null; postal_code: string | null; main_activity?: string | null; parent_company?: string | null };
  facilities: { name: string; type: string; capacity_tph: number | null; area_ha: number | null; latitude?: number | null; longitude?: number | null }[];
  period: { id: number; year: number; revision: number; status: string; locked_at: string | null; locked_by: string | null };
  calculation: {
    id: number; version: number; created_at: string | null; created_by: string | null;
    gwp_set: "AR5" | "AR6"; allocation_method: "economic" | "mass"; stale: boolean; has_draft_factors: boolean;
    direct_t: number; indirect_t: number; upstream_t: number; total_t: number; biogenic_co2_t: number;
    lines: { key: string; name: string; group: "direct" | "indirect" | "upstream"; scope: string; value_t: number; source: string }[];
    allocations: (Allocation & { cn_code: string | null; product_name: string })[];
    excluded: ExcludedCategory[];
    defaults_used: Record<string, string>;
  };
  factors: { code: string; name: string; value: string; unit: string; status: string; source: string }[];
  verify_path: string | null;
  /** Ringkasan batas CBAM; null pada kalkulasi lama. */
  cbam?: null | {
    basis: string; determination: "actual" | "default";
    embedded_dir_t: number; embedded_indir_t: number; embedded_total_t: number; precursor_t: number;
    verification: CbamVerification; carbon_price: CbamCarbonPriceResult;
    allocations: (CbamResult["allocations"][number] & { cn_code: string | null })[];
  };
}

/** Hasil cek keaslian publik (GET /api/public/statements/{kode}). */
export interface StatementCheck {
  code: string;
  number: string;
  sha256: string;
  status: "valid" | "superseded";
  superseded_at: string | null;
  replaced_by: string | null;
  company: string | null;
  legal_id: string | null;
  year: number;
  revision: number;
  issued_at: string | null;
  total_t: number;
  products: { code: string; name: string; see_total: number }[];
  /** Angka batas CBAM untuk dicocokkan dengan berkas komunikasi emisi (XML). */
  cbam?: { embedded_total_t: number; verified: boolean; products: { code: string; see_total: number }[] } | null;
}

/** Emisi tertanam menurut batas CBAM (Reg. 2023/956), dihitung berdampingan dengan jejak karbon produk. */
export interface CbamResult {
  scope?: { status: "mandatory" | "mixed" | "simulation"; note: string };
  basis: string;
  attr_dir_t: number;
  attr_indir_t?: number;
  precursor_t: number;
  precursor_dir_t?: number;
  precursor_indir_t?: number;
  embedded_dir_t: number;
  embedded_indir_t: number;
  embedded_total_t: number;
  activity_level_t: number;
  biomass_not_zero_rated_t: number;
  allocation: "mass";
  lines: { key: string; name: string; kind: "direct" | "indirect" | "precursor"; formula: string; calc: string; value_t: number }[];
  outside: { key: string; name: string; value_t: number; reason: string }[];
  /** peringatan kepatuhan CBAM (mis. prekursor tanpa SEE pemasok); kosong/absen pada hasil lama */
  warnings?: string[];
  allocations: { code: string; name: string; tonnes: number; share: number; see_dir: number; see_indir: number; see_total: number; carbon_price_eur_per_t?: number }[];
  /** Absen pada hasil lama. */
  precursors?: CbamPrecursor[];
  determination?: "actual" | "default";
  determination_note?: string;
  precursor_methods?: Record<"supplier" | "supplier_total" | "default", number>;
  verification?: CbamVerification;
  carbon_price?: CbamCarbonPriceResult;
  /** Estimasi sertifikat CBAM (1 sertifikat = 1 t CO2e); absen pada hasil lama. */
  certificates?: CbamCertificates;
}

export interface CbamCertificates {
  unit: string;
  year: number | null;
  mandatory: boolean;
  gross: number;
  obligation_share: number;
  obligation_share_source: "schedule" | "manual";
  adjusted: number;
  price_reduction: number;
  net: number;
  price_eur: number | null;
  cost_eur: number | null;
  cost_gross_eur: number | null;
  quarterly_min: number[];
  per_product: { code: string; name: string; tonnes: number; certificates_per_t: number; gross: number; adjusted: number }[];
  deadlines: { declaration_surrender: string | null; repurchase_request: string | null; repurchase_limit: string; cancellation: string };
  notes: string[];
}

/** Status satu material terhadap EE_InpMat (Annex IV titik 3 & 4.1). */
export interface CbamPrecursor {
  name: string;
  cn_code: string;
  sector: string | null;
  sector_name: string;
  country: string;
  quantity_t: number;
  status: "counted" | "unclassified" | "excluded";
  method: "supplier" | "supplier_total" | "default" | "none";
  see_dir: number;
  see_indir: number;
  emb_dir_t: number;
  emb_indir_t: number;
  markup?: number;
  /** "country:CN" = nilai bawaan negara asal; "sector" = nilai bawaan sektor (Annex IV titik 4.1). */
  default_basis?: string;
  reason: string;
  notes: string[];
}

export interface CbamVerification {
  status: "unverified" | "verified";
  verifier_name?: string | null;
  accreditation_id?: string | null;
  report_date?: string | null;
  report_ref?: string | null;
  verified?: boolean;
}

export interface CarbonPriceEntry {
  country: string;
  instrument: string;
  currency: string;
  price_per_t: string;
  rebate_per_t: string;
  fx_per_eur: string | null;
  covered_t: string;
  evidence: string | null;
  certifier_name: string | null;
  certifier_contact: string | null;
  /** dihitung backend */
  effective_eur_per_t?: number;
  paid_eur?: number;
}

export interface CbamCarbonPriceResult {
  status: "unset" | "none" | "paid";
  entries: CarbonPriceEntry[];
  paid_eur_total: number;
  covered_t: number;
  effective_eur_per_t: number;
  note?: string;
}

/** GET/PUT /api/periods/{id}/cbam — data CBAM periode + daftar kesiapan ekspor. */
export interface CbamInfo {
  verification: CbamVerification;
  carbon_price: { status: "unset" | "none" | "paid"; entries: CarbonPriceEntry[] };
  certificate?: { price_eur: number | string | null; obligation_share: number | string | null };
  year?: number;
  readiness: { key: string; name: string; ok: boolean; ref: string; note: string }[];
  locked: boolean;
}

/** Pesan: review = perusahaan ↔ admin peninjau; support = perusahaan ↔ superadmin. */
export type MessageChannel = "review" | "support";

export interface MessageThread {
  company_id: number;
  company_name: string;
  channel: MessageChannel;
  can_write: boolean;
  unread: number;
  last: { body: string; at: string | null; sender_role: string } | null;
}

export interface ChatMessage {
  id: number;
  body: string;
  sender_id: number | null;
  sender_name: string;
  sender_role: "company" | "admin" | "superadmin";
  created_at: string | null;
  document: { id: number; name: string } | null;
  period: { id: number; year: number } | null;
  attachments: MessageAttachment[];
}

/** Lampiran pesan: gambar/PDF, tidak ikut perhitungan sampai dijadikan dokumen periode. */
export interface MessageAttachment {
  id: number;
  name: string;
  mime: string;
  size: number;
  is_image: boolean;
  promoted_document_id: number | null;
}

export interface ThreadDetail {
  company_id: number;
  company_name: string;
  channel: MessageChannel;
  can_write: boolean;
  messages: ChatMessage[];
}

export interface CalcPoint {
  version: number; created_at: string | null; total_t: number; direct_t: number; indirect_t: number; upstream_t: number;
  cbam_t: number | null; see: Record<string, number>;
}
export interface Insights {
  years: (CalcPoint & { year: number; period_id: number; status: string })[];
  versions: CalcPoint[];
  ffb_processed_t: number;
  electricity_mwh: number;
}
