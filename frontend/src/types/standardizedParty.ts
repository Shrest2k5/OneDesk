export type PartyType = 'customer' | 'vendor' | 'contact' | 'organization'

export interface StandardAddress {
  street?: string | null
  street2?: string | null
  city?: string | null
  postal_code?: string | null
  state?: string | null
  country?: string | null
}

export interface StandardParty {
  id: string
  external_id: string
  party_types: PartyType[]
  display_name?: string | null
  legal_name?: string | null
  first_name?: string | null
  last_name?: string | null
  email?: string | null
  phone?: string | null
  mobile?: string | null
  is_company?: boolean | null
  is_active?: boolean | null
  parent_external_id?: string | null
  commercial_external_id?: string | null
  address?: StandardAddress | null
  currency_code?: string | null
  tax_identifier?: string | null
  source_created_at?: string | null
  source_updated_at?: string | null
  provider_fields: Record<string, unknown>
  raw_payload: Record<string, unknown>
}

export interface StandardizedPartiesResponse {
  data: StandardParty[]
  pagination: { page: number; per_page: number; count: number; total: number; more_records: boolean }
}

export interface StandardizedPartyListParams {
  page: number
  per_page: number
  search?: string
  party_type?: PartyType
  include_archived?: boolean
  sort_by?: 'name' | 'created_at' | 'updated_at'
  sort_order?: 'asc' | 'desc'
}
