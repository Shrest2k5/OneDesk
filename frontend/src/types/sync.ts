export type SyncStatus = 'pending' | 'in_progress' | 'completed' | 'failed'

export type SyncResourceType =
  | 'contacts'
  | 'leads'
  | 'deals'
  | 'accounts'
  | 'customers'
  | 'vendors'
  | 'items'
  | 'sales_invoices'
  | 'vendor_bills'
  | 'credit_notes'
  | 'payments'
  | 'transactions'

export interface SyncRequest {
  resource_type: SyncResourceType
  incremental?: boolean
  async_mode?: boolean
}

export interface SyncHistory {
  id: string
  integration_id: string
  resource_type: string
  status: SyncStatus
  records_processed: number
  records_inserted: number
  records_updated: number
  records_failed: number
  started_at: string
  completed_at?: string | null
  error_message?: string | null
}

