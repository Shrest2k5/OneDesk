export type StandardBillDocumentStatus = 'draft' | 'issued' | 'posted' | 'cancelled' | 'unknown'
export type StandardBillPaymentStatus = 'unpaid' | 'partially_paid' | 'paid' | 'in_payment' | 'unknown'

export interface StandardBillLineItem {
  external_id?: string | null
  product_id?: string | null
  description?: string | null
  quantity?: string | number | null
  unit_price?: string | number | null
  discount_amount?: string | number | null
  subtotal?: string | number | null
  tax_amount?: string | number | null
  total_amount?: string | number | null
  account_id?: string | null
  tax_details?: unknown
  provider_fields: Record<string, unknown>
}

export interface StandardBill {
  external_id: string
  bill_id: string
  bill_number?: string | null
  reference_number?: string | null
  vendor_id?: string | null
  vendor_name?: string | null
  vendor?: unknown
  bill_date?: string | null
  due_date?: string | null
  document_status: StandardBillDocumentStatus
  payment_status: StandardBillPaymentStatus
  currency_code?: string | null
  currency_symbol?: string | null
  exchange_rate?: string | number | null
  subtotal?: string | number | null
  tax_amount?: string | number | null
  discount_amount?: string | number | null
  total_amount?: string | number | null
  amount_paid?: string | number | null
  balance_due?: string | number | null
  line_items: StandardBillLineItem[]
  attachments: unknown[]
  notes?: unknown
  created_at?: string | null
  updated_at?: string | null
  provider_fields: Record<string, unknown>
  raw_payload: Record<string, unknown>
  source_created_at?: string | null
  source_updated_at?: string | null
}

export interface StandardizedBillsResponse {
  data: StandardBill[]
  pagination: { page: number; per_page: number; count: number; total: number; more_records: boolean }
}

export interface StandardizedBillListParams {
  page: number
  per_page: number
  search?: string
  document_status?: StandardBillDocumentStatus
  payment_status?: StandardBillPaymentStatus
  vendor_id?: string
  sort_by?: 'bill_date' | 'total'
  sort_order?: 'asc' | 'desc'
}
