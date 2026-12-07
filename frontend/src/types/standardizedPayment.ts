export type PaymentDirection = 'inbound' | 'outbound'
export type PaymentPartyType = 'customer' | 'vendor'
export type PaymentDocumentStatus = 'draft' | 'posted' | 'cancelled' | 'reconciled' | 'unknown'
export type PaymentSettlementStatus = 'unsettled' | 'partially_settled' | 'settled' | 'in_payment' | 'unknown'

export interface StandardPaymentAllocation { external_id?: string | null; document_type?: string | null; document_id?: string | null; document_number?: string | null; allocated_amount?: string | number | null; allocation_date?: string | null }
export interface StandardPayment {
  payment_id: string; external_id: string; payment_number?: string | null; reference_number?: string | null
  direction: PaymentDirection; party_type?: PaymentPartyType | null; party_id?: string | null; party_name?: string | null
  payment_date?: string | null; document_status: PaymentDocumentStatus; provider_status?: string | null; settlement_status: PaymentSettlementStatus
  currency_code?: string | null; currency_symbol?: string | null; currency_id?: string | null; amount?: string | number | null
  payment_method?: string | null; journal_id?: string | null; journal_name?: string | null
  amount_allocated?: string | number | null; amount_unallocated?: string | number | null
  allocations: StandardPaymentAllocation[]; refunds: unknown[]
}
export interface StandardizedPaymentsResponse { data: StandardPayment[]; pagination: { page: number; per_page: number; count: number; total: number; more_records: boolean } }
export interface StandardizedPaymentListParams { page?: number; per_page?: number; search?: string; direction?: PaymentDirection; party_type?: PaymentPartyType; status?: string; start_date?: string; end_date?: string; sort_by?: 'payment_date' | 'amount'; sort_order?: 'asc' | 'desc' }
