import React, { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Building2, Mail, Phone, RefreshCw, Search, Users } from 'lucide-react'
import { integrationsApi } from '@/api/integrations'
import { useIntegrations } from '@/context/IntegrationContext'
import { Card } from '@/components/common/Card'
import { Button } from '@/components/common/Button'
import { Badge } from '@/components/common/Badge'
import { EmptyState } from '@/components/common/EmptyState'
import { Pagination } from '@/components/common/Pagination'
import { TableSkeleton } from '@/components/common/LoadingSkeleton'
import type { PartyType, StandardParty } from '@/types/standardizedParty'

interface Props {
  product: 'books' | 'erp'
  provider: 'zoho' | 'odoo'
  title: string
  description: string
  noConnectionTitle: string
  noConnectionDescription: string
  emptyDescription: string
  refresh: (integrationId: string) => Promise<unknown>
}

const roleVariant: Record<PartyType, 'active' | 'primary' | 'pending' | 'neutral'> = {
  customer: 'primary', vendor: 'pending', contact: 'neutral', organization: 'active',
}

const RoleBadges: React.FC<{ types: PartyType[] }> = ({ types }) => (
  <div className="flex flex-wrap gap-1">{types.length ? types.map(type => <Badge key={type} variant={roleVariant[type]}>{type}</Badge>) : <span className="text-slate-400">—</span>}</div>
)

export const StandardizedPartiesView: React.FC<Props> = (props) => {
  const { getIntegrationForProduct, isLoading: integrationsLoading } = useIntegrations()
  const selected = getIntegrationForProduct(props.product)
  const integrationId = selected?.provider === props.provider ? selected.id : null
  const ready = Boolean(!integrationsLoading && integrationId)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [partyType, setPartyType] = useState<PartyType | ''>('')
  const [includeArchived, setIncludeArchived] = useState(true)
  const [sortBy, setSortBy] = useState<'name' | 'created_at' | 'updated_at'>('name')
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('asc')
  const queryClient = useQueryClient()

  const parties = useQuery({
    queryKey: ['standardized-parties', props.product, props.provider, integrationId, page, search, partyType, includeArchived, sortBy, sortOrder],
    queryFn: () => integrationsApi.listStandardizedParties(integrationId!, {
      page, per_page: 25, search: search || undefined, party_type: partyType || undefined,
      include_archived: includeArchived, sort_by: sortBy, sort_order: sortOrder,
    }),
    enabled: ready,
  })
  const refresh = useMutation({
    mutationFn: () => props.refresh(integrationId!),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['standardized-parties', props.product, props.provider, integrationId] }),
  })

  useEffect(() => setPage(1), [integrationId, search, partyType, includeArchived, sortBy, sortOrder])

  if (!integrationId) return <Card><EmptyState icon={Users} title={props.noConnectionTitle} description={props.noConnectionDescription} actionLabel="Go to Integrations" onAction={() => { window.location.href = '/integrations' }} /></Card>

  const response = parties.data
  return <div className="space-y-6">
    {refresh.isError && <div className="rounded-lg bg-red-50 p-3 text-xs text-red-700">Synchronization failed: {(refresh.error as Error).message}</div>}
    <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4"><div><h2 className="text-xl font-bold text-slate-900">{props.title}</h2><p className="text-sm text-slate-500">{props.description}</p><p className="text-xs text-indigo-600 mt-1">{selected?.connection_name} · {props.provider === 'zoho' ? 'Zoho Books' : 'Odoo'}</p></div><Button variant="primary" size="sm" onClick={() => refresh.mutate()} isLoading={refresh.isPending} leftIcon={<RefreshCw className="w-3.5 h-3.5" />}>Synchronize</Button></div>
    <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">{[['Total parties', response?.pagination.total], ['Current page', response?.pagination.count], ['Provider', props.provider === 'zoho' ? 'Zoho Books' : 'Odoo']].map(([label, value]) => <Card key={String(label)} noPadding className="p-4"><div className="text-xs uppercase tracking-wider text-slate-500">{label}</div><div className="mt-2 text-2xl font-bold text-slate-900">{value ?? '—'}</div></Card>)}</div>
    <Card noPadding><div className="p-4 border-b border-slate-100 flex flex-col lg:flex-row gap-3"><div className="relative flex-1"><Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" /><input className="w-full bg-slate-50 border border-slate-200 rounded-lg pl-9 pr-3 py-1.5 text-xs" placeholder="Search name, email or phone" value={search} onChange={e => setSearch(e.target.value)} /></div><select className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" value={partyType} onChange={e => setPartyType(e.target.value as PartyType | '')}><option value="">All roles</option><option value="customer">Customers</option><option value="vendor">Vendors</option><option value="contact">Contacts</option><option value="organization">Organizations</option></select><label className="flex items-center gap-2 text-xs text-slate-600 px-2"><input type="checkbox" checked={includeArchived} onChange={e => setIncludeArchived(e.target.checked)} /> Include archived</label><select className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" value={sortBy} onChange={e => setSortBy(e.target.value as 'name' | 'created_at' | 'updated_at')}><option value="name">Name</option><option value="created_at">Created date</option><option value="updated_at">Updated date</option></select><select className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs" value={sortOrder} onChange={e => setSortOrder(e.target.value as 'asc' | 'desc')}><option value="asc">Ascending</option><option value="desc">Descending</option></select></div>
      {parties.isLoading ? <TableSkeleton rows={8} columns={8} /> : parties.error ? <div className="p-8"><EmptyState icon={Users} title="Unable to load standardized parties" description={(parties.error as Error).message} actionLabel="Retry" onAction={() => parties.refetch()} /></div> : !response?.data.length ? <div className="p-8"><EmptyState icon={Users} title="No parties found" description={props.emptyDescription} actionLabel="Synchronize" onAction={() => refresh.mutate()} /></div> : <div className="overflow-x-auto"><table className="w-full min-w-[1000px] text-left text-xs"><thead className="bg-slate-50 text-[11px] uppercase text-slate-500"><tr><th className="p-4">Name</th><th className="p-4">Company / Parent</th><th className="p-4">Roles</th><th className="p-4">Email</th><th className="p-4">Phone</th><th className="p-4">Address</th><th className="p-4">Currency</th><th className="p-4">Status</th></tr></thead><tbody className="divide-y divide-slate-100">{response.data.map((party: StandardParty) => <tr key={`${props.provider}-${integrationId}-${party.external_id}`}><td className="p-4 font-semibold text-slate-900">{party.display_name || party.legal_name || '—'}<div className="text-[10px] text-slate-400 font-mono">#{party.external_id}</div></td><td className="p-4">{party.parent_external_id ? <span className="flex items-center gap-1"><Building2 className="w-3 h-3" />#{party.parent_external_id}</span> : party.is_company ? 'Company' : '—'}</td><td className="p-4"><RoleBadges types={party.party_types} /></td><td className="p-4">{party.email ? <span className="flex items-center gap-1"><Mail className="w-3 h-3" />{party.email}</span> : '—'}</td><td className="p-4">{party.phone || party.mobile ? <span className="flex items-center gap-1"><Phone className="w-3 h-3" />{party.phone || party.mobile}</span> : '—'}</td><td className="p-4">{party.address ? [party.address.street, party.address.city, party.address.state, party.address.country].filter(Boolean).join(', ') || '—' : '—'}</td><td className="p-4">{party.currency_code || '—'}</td><td className="p-4">{party.is_active === false ? <Badge variant="failed">Archived</Badge> : party.is_active === true ? <Badge variant="active">Active</Badge> : <Badge variant="neutral">Unknown</Badge>}</td></tr>)}</tbody></table></div>}
      <Pagination pagination={response?.pagination} onPageChange={setPage} isLoading={parties.isFetching} />
    </Card>
  </div>
}
