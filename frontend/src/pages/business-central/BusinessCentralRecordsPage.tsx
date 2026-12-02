import React, { useEffect, useMemo, useState } from 'react'
import { Building2, Package, RefreshCw, Search, Users, Wrench } from 'lucide-react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { integrationsApi } from '@/api/integrations'
import { useIntegrations } from '@/context/IntegrationContext'
import type { BusinessCentralRecord, BusinessCentralResourceType } from '@/types/integration'
import { Card } from '@/components/common/Card'
import { Button } from '@/components/common/Button'
import { EmptyState } from '@/components/common/EmptyState'
import { Pagination } from '@/components/common/Pagination'
import { TableSkeleton } from '@/components/common/LoadingSkeleton'
import { formatDate } from '@/lib/utils'
import { syncApi } from '@/api/sync'

const pageConfig: Record<Extract<BusinessCentralResourceType, 'customers' | 'vendors' | 'contacts' | 'items'>, { title: string; singular: string; icon: typeof Users; description: string }> = {
  customers: { title: 'Business Central Customers', singular: 'customer', icon: Users, description: 'Customers synchronized from the selected Business Central company.' },
  vendors: { title: 'Business Central Vendors', singular: 'vendor', icon: Building2, description: 'Vendors synchronized from the selected Business Central company.' },
  contacts: { title: 'Business Central Contacts', singular: 'contact', icon: Users, description: 'Contacts synchronized from the selected Business Central company.' },
  items: { title: 'Business Central Items', singular: 'item', icon: Package, description: 'Items synchronized from the selected Business Central company.' },
}

interface BusinessCentralRecordsPageProps {
  resourceType: Extract<BusinessCentralResourceType, 'customers' | 'vendors' | 'contacts' | 'items'>
}

const value = (record: BusinessCentralRecord, ...keys: string[]) => {
  for (const key of keys) {
    const item = record.raw_data?.[key]
    if (item !== undefined && item !== null && item !== '') return String(item)
  }
  return '—'
}

export const BusinessCentralRecordsPage: React.FC<BusinessCentralRecordsPageProps> = ({ resourceType }) => {
  const { integrations, activeIntegrationId, isLoading: integrationsLoading } = useIntegrations()
  const queryClient = useQueryClient()
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const config = pageConfig[resourceType]
  const Icon = config.icon
  const integration = useMemo(() => (
    integrations.find(item => item.id === activeIntegrationId && item.provider === 'business_central' && item.product === 'erp' && item.status === 'active')
      || integrations.find(item => item.provider === 'business_central' && item.product === 'erp' && item.status === 'active')
      || null
  ), [activeIntegrationId, integrations])
  const integrationId = integration?.id || ''

  const records = useQuery({
    queryKey: ['business-central-records', integrationId, resourceType, page, search],
    queryFn: () => integrationsApi.listBusinessCentralRecords(integrationId, resourceType, { page, per_page: 25, search: search || undefined }),
    enabled: !integrationsLoading && !!integrationId,
  })
  const history = useQuery({
    queryKey: ['business-central-last-sync', integrationId, resourceType],
    queryFn: () => syncApi.getSyncHistory(integrationId, 50),
    enabled: !!integrationId,
  })
  const sync = useMutation({
    mutationFn: (incremental: boolean) => syncApi.triggerSync(integrationId, { resource_type: resourceType, incremental, async_mode: false }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['business-central-records', integrationId, resourceType] })
      queryClient.invalidateQueries({ queryKey: ['business-central-last-sync', integrationId, resourceType] })
    },
  })

  useEffect(() => { setPage(1) }, [integrationId, resourceType, search])

  if (!integrationId || !integration) {
    return <Card><EmptyState icon={Wrench} title="No active Business Central company" description="Connect Business Central and select an environment and company before viewing synchronized data." actionLabel="Open Integrations" onAction={() => { window.location.href = '/integrations' }} /></Card>
  }

  const rows = records.data?.data || []
  return <div className="space-y-6">
    <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
      <div>
        <h2 className="text-xl font-bold text-slate-900 tracking-tight">{config.title}</h2>
        <p className="text-sm text-slate-500">{config.description}</p>
        <p className="text-xs text-indigo-600 mt-1">{integration.connection_name} · {integration.business_central_company_name || integration.business_central_company_id}</p>
      </div>
      <div className="flex flex-wrap gap-2"><Button variant="outline" size="sm" onClick={() => sync.mutate(false)} isLoading={sync.isPending && sync.variables === false}>Full sync</Button><Button variant="primary" size="sm" onClick={() => sync.mutate(true)} isLoading={sync.isPending && sync.variables === true}>Incremental sync</Button><Button variant="outline" size="sm" onClick={() => records.refetch()} isLoading={records.isFetching} leftIcon={<RefreshCw className="w-3.5 h-3.5" />}>Refresh</Button></div>
    </div>

    {sync.isError && <div className="rounded-lg bg-rose-50 border border-rose-200 p-3 text-xs text-rose-700">Synchronization failed: {(sync.error as Error).message}</div>}
    {history.data?.find(job => job.resource_type === resourceType && job.status === 'completed')?.completed_at && <div className="text-xs text-slate-500">Last successful synchronization: {formatDate(history.data.find(job => job.resource_type === resourceType && job.status === 'completed')?.completed_at)}</div>}
    <Card noPadding>
      <div className="p-4 border-b border-slate-100 flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
          <input className="w-full bg-slate-50 border border-slate-200 rounded-lg pl-9 pr-3 py-1.5 text-xs" placeholder={`Search ${config.singular}s`} value={search} onChange={event => setSearch(event.target.value)} />
        </div>
      </div>
      {records.isLoading ? <TableSkeleton rows={8} columns={6} /> : records.isError ? <div className="p-8"><EmptyState icon={Icon} title={`Unable to load ${config.singular}s`} description={(records.error as Error).message} actionLabel="Retry" onAction={() => records.refetch()} /></div> : !rows.length ? <div className="p-8"><EmptyState icon={Icon} title={`No ${config.singular}s found`} description={`Run a Business Central ${config.singular} synchronization to retrieve records for this company.`} actionLabel="Open Sync Center" onAction={() => { window.location.href = '/sync' }} /></div> : <div className="overflow-x-auto"><table className="w-full min-w-[850px] text-left text-xs"><thead className="bg-slate-50 text-[11px] uppercase text-slate-500"><tr><th className="p-4">Name</th><th className="p-4">Number</th><th className="p-4">Email</th><th className="p-4">Phone</th><th className="p-4">Status</th><th className="p-4">Last synchronized</th></tr></thead><tbody className="divide-y divide-slate-100">{rows.map(record => <tr key={record.id}><td className="p-4 font-semibold text-slate-900">{value(record, 'display_name', 'name', 'description')}<div className="text-[10px] text-slate-400 font-mono">{record.external_record_id}</div></td><td className="p-4 font-mono text-slate-600">{value(record, resourceType === 'customers' ? 'customer_number' : resourceType === 'vendors' ? 'vendor_number' : resourceType === 'items' ? 'item_number' : 'contact_number')}</td><td className="p-4 text-slate-600">{value(record, 'email')}</td><td className="p-4 text-slate-600">{value(record, 'phone')}</td><td className="p-4 text-slate-600 capitalize">{value(record, 'status')}</td><td className="p-4 text-slate-500">{formatDate(record.last_synced_at)}</td></tr>)}</tbody></table></div>}
      <Pagination pagination={records.data?.pagination} onPageChange={setPage} isLoading={records.isFetching} />
    </Card>
  </div>
}
