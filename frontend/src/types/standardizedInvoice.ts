export type DocumentStatus = 'draft' | 'issued' | 'posted' | 'cancelled' | 'unknown'
export type PaymentStatus = 'unpaid' | 'partially_paid' | 'paid' | 'in_payment' | 'unknown'

export interface StandardInvoiceLineItem {
  external_id?: string | null
  product_id?: string | null
  description?: string | null
  quantity: string | number
  unit_price: string | number
  discount_amount: string | number
  subtotal: string | number
  tax_amount: string | number
  total_amount: string | number
  account_id?: string | null
  provider_fields?: Record<string, unknown>
}

export interface StandardInvoice {
  invoice_id: string
  external_id: string
  invoice_number?: string | null
  customer_id?: string | null
  customer_name?: string | null
  invoice_date?: string | null
  due_date?: string | null
  document_status: DocumentStatus
  payment_status: PaymentStatus
  currency_code?: string | null
  subtotal: string | number
  tax_amount: string | number
  total_amount: string | number
  amount_paid: string | number
  balance_due: string | number
  line_items: StandardInvoiceLineItem[]
  provider_fields: Record<string, unknown>
  raw_payload: Record<string, unknown>
  source_created_at?: string | null
  source_updated_at?: string | null
}

export interface StandardizedInvoicesResponse {
  data: StandardInvoice[]
  pagination: { page: number; per_page: number; count: number; total: number; more_records: boolean }
}

export interface StandardizedInvoiceListParams {
  page: number
  per_page: number
  search?: string
  document_status?: DocumentStatus
  payment_status?: PaymentStatus
  customer_id?: string
  sort_by?: 'invoice_date' | 'total'
  sort_order?: 'asc' | 'desc'
}
