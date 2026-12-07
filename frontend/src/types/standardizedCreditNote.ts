export type CreditNotePartyType = 'customer' | 'vendor'
export type CreditNoteDocumentStatus = 'draft' | 'issued' | 'posted' | 'cancelled' | 'unknown'
export type CreditNoteSettlementStatus = 'unsettled' | 'partially_settled' | 'settled' | 'in_payment' | 'unknown'
export type CreditNoteRefundStatus = 'not_refunded' | 'partially_refunded' | 'refunded' | 'unknown'

export interface StandardCreditNoteLineItem {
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
  provider_fields?: Record<string, unknown>
}

export interface StandardCreditNoteLink {
  external_id?: string | null
  document_type?: string | null
  document_number?: string | null
  relationship?: string | null
  amount?: string | number | null
  provider_fields?: Record<string, unknown>
}

export interface StandardCreditNote {
  credit_note_id: string
  external_id: string
  credit_note_number?: string | null
  reference_number?: string | null
  party_type?: CreditNotePartyType | null
  provider_document_type?: string | null
  party_id?: string | null
  party_name?: string | null
  credit_note_date?: string | null
  document_status: CreditNoteDocumentStatus
  provider_status?: string | null
  settlement_status: CreditNoteSettlementStatus
  provider_payment_state?: string | null
  refund_status: CreditNoteRefundStatus
  currency_code?: string | null
  currency_symbol?: string | null
  currency_id?: string | null
  subtotal?: string | number | null
  tax_amount?: string | number | null
  total_amount?: string | number | null
  amount_settled?: string | number | null
  balance_due?: string | number | null
  amount_refunded?: string | number | null
  source_document?: string | null
  reversed_document_id?: string | null
  linked_documents: StandardCreditNoteLink[]
  allocations: unknown[]
  refunds: unknown[]
  line_items: StandardCreditNoteLineItem[]
}

export interface StandardizedCreditNotesResponse {
  data: StandardCreditNote[]
  pagination: { page: number; per_page: number; count: number; total: number; more_records: boolean }
}

export interface StandardizedCreditNoteListParams {
  page?: number
  per_page?: number
  search?: string
  party_type?: CreditNotePartyType
  status?: string
  settlement_status?: CreditNoteSettlementStatus
  start_date?: string
  end_date?: string
  sort_by?: 'credit_note_date' | 'total'
  sort_order?: 'asc' | 'desc'
}
