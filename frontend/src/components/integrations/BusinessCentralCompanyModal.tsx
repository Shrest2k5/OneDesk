import React, { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, RefreshCw, Building2, AlertCircle, AlertTriangle, Layers } from 'lucide-react'
import { Modal } from '@/components/common/Modal'
import { Button } from '@/components/common/Button'
import { EmptyState } from '@/components/common/EmptyState'
import { TableSkeleton } from '@/components/common/LoadingSkeleton'
import { integrationsApi } from '@/api/integrations'
import { useIntegrations } from '@/context/IntegrationContext'
import type { Integration } from '@/types/integration'

interface BusinessCentralCompanyModalProps {
  isOpen: boolean
  onClose: () => void
  integration: Integration
}

export const BusinessCentralCompanyModal: React.FC<BusinessCentralCompanyModalProps> = ({
  isOpen,
  onClose,
  integration,
}) => {
  const queryClient = useQueryClient()
  const { refetchIntegrations } = useIntegrations()

  const [selectedEnvironment, setSelectedEnvironment] = useState<string>(
    integration.business_central_environment_name || ''
  )
  const [selectError, setSelectError] = useState<string | null>(null)

  // Query available environments
  const environmentsQuery = useQuery({
    queryKey: ['bc-environments', integration.id],
    queryFn: () => integrationsApi.listBusinessCentralEnvironments(integration.id),
    enabled: isOpen,
    staleTime: 60000,
  })

  // Set default environment when list is loaded
  useEffect(() => {
    if (!environmentsQuery.data?.data?.length) return

    const envs = environmentsQuery.data.data
    const currentName = selectedEnvironment || integration.business_central_environment_name

    if (currentName && envs.some((e) => e.name.toLowerCase() === currentName.toLowerCase())) {
      const match = envs.find((e) => e.name.toLowerCase() === currentName.toLowerCase())
      if (match && selectedEnvironment !== match.name) {
        setSelectedEnvironment(match.name)
      }
    } else {
      // Default to "Production" if available, else first environment
      const prodEnv = envs.find((e) => e.name.toLowerCase() === 'production')
      setSelectedEnvironment(prodEnv ? prodEnv.name : envs[0].name)
    }
  }, [environmentsQuery.data, integration.business_central_environment_name, selectedEnvironment])

  // Query companies in the selected environment
  const companiesQuery = useQuery({
    queryKey: ['bc-companies', integration.id, selectedEnvironment],
    queryFn: () => integrationsApi.listBusinessCentralCompanies(integration.id, selectedEnvironment),
    enabled: isOpen && !!selectedEnvironment,
    staleTime: 30000,
  })

  // Select company mutation
  const selectMutation = useMutation({
    mutationFn: (companyId: string) =>
      integrationsApi.selectBusinessCentralCompany(integration.id, companyId, selectedEnvironment),
    onSuccess: async () => {
      setSelectError(null)
      await queryClient.invalidateQueries({ queryKey: ['integrations'] })
      await queryClient.invalidateQueries({ queryKey: ['bc-companies', integration.id] })
      await refetchIntegrations()
      onClose()
    },
    onError: (err: any) => {
      const detail = err?.response?.data?.detail
      setSelectError(detail || err.message || 'Failed to activate the selected Business Central company.')
    },
  })

  const environments = environmentsQuery.data?.data || []
  const discoveryWarning = environmentsQuery.data?.warning
  const companies = companiesQuery.data || []

  return (
    <Modal
      isOpen={isOpen}
      onClose={() => !selectMutation.isPending && onClose()}
      title={`Business Central Companies — ${integration.connection_name}`}
      description="Select an environment and activate a company to link with your OneDesk unified ERP integration."
      maxWidth="lg"
    >
      <div className="space-y-4 pt-2">
        {/* Error notification */}
        {selectError && (
          <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-start gap-2">
            <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
            <div className="flex-1 leading-relaxed">{selectError}</div>
          </div>
        )}

        {/* Discovery warning notice */}
        {discoveryWarning && (
          <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-xs flex items-start gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
            <div className="flex-1 leading-relaxed">
              <span className="font-semibold">Discovery Notice: </span>
              {discoveryWarning}
            </div>
          </div>
        )}

        {/* Environments Header & Dropdown */}
        <div className="bg-slate-50 border border-slate-200/80 rounded-xl p-3.5 space-y-2">
          <div className="flex items-center justify-between">
            <label className="block text-xs font-semibold text-slate-700">Environment</label>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                environmentsQuery.refetch()
                if (selectedEnvironment) companiesQuery.refetch()
              }}
              isLoading={environmentsQuery.isFetching || companiesQuery.isFetching}
              leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
            >
              Refresh
            </Button>
          </div>

          {environmentsQuery.isLoading ? (
            <div className="h-9 bg-slate-200 animate-pulse rounded-lg" />
          ) : environmentsQuery.isError ? (
            <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-center justify-between">
              <span>Failed to load environments from Microsoft Entra.</span>
              <Button variant="outline" size="sm" onClick={() => environmentsQuery.refetch()}>
                Retry
              </Button>
            </div>
          ) : environments.length === 0 ? (
            <div className="text-xs text-slate-500 italic">No environments discovered.</div>
          ) : (
            <div className="flex items-center gap-2">
              <select
                value={selectedEnvironment}
                onChange={(e) => {
                  setSelectedEnvironment(e.target.value)
                  setSelectError(null)
                }}
                disabled={selectMutation.isPending}
                className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs font-medium text-slate-900 focus:outline-none focus:ring-2 focus:ring-teal-500 shadow-sm"
              >
                {environments.map((env) => (
                  <option key={env.name} value={env.name}>
                    {env.name} {env.type ? `(${env.type})` : ''} {env.status ? `— ${env.status}` : ''}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        {/* Companies Section */}
        <div className="space-y-2">
          <div className="flex items-center justify-between px-0.5">
            <span className="text-xs font-semibold text-slate-700">
              Available Companies {selectedEnvironment ? `in "${selectedEnvironment}"` : ''}
            </span>
            {companies.length > 0 && (
              <span className="text-[11px] text-slate-500 font-medium">
                {companies.length} {companies.length === 1 ? 'company' : 'companies'} found
              </span>
            )}
          </div>

          {!selectedEnvironment ? (
            <div className="p-6 text-center text-xs text-slate-500">
              Please select an environment above to discover available companies.
            </div>
          ) : companiesQuery.isLoading ? (
            <TableSkeleton rows={3} columns={2} />
          ) : companiesQuery.isError ? (
            <div className="p-4 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center justify-between">
              <div>
                <div className="font-semibold">Unable to load companies</div>
                <div className="text-[11px] mt-0.5 text-rose-700">
                  {(companiesQuery.error as any)?.response?.data?.detail ||
                    'Microsoft Business Central denied access or returned an error.'}
                </div>
              </div>
              <Button variant="outline" size="sm" onClick={() => companiesQuery.refetch()}>
                Retry
              </Button>
            </div>
          ) : companies.length === 0 ? (
            <EmptyState
              icon={Building2}
              title="No Companies Found"
              description={`No Business Central companies were discovered in the "${selectedEnvironment}" environment.`}
              actionLabel="Refresh Companies"
              onAction={() => companiesQuery.refetch()}
            />
          ) : (
            <div className="space-y-2 max-h-[320px] overflow-y-auto pr-1">
              {companies.map((company) => {
                const isSelected =
                  integration.business_central_company_id === company.id &&
                  integration.business_central_environment_name === selectedEnvironment

                return (
                  <div
                    key={company.id}
                    className={`flex items-center justify-between rounded-xl border p-3.5 transition-colors ${
                      isSelected
                        ? 'border-emerald-300 bg-emerald-50/40'
                        : 'border-slate-200/90 bg-white hover:bg-slate-50/60'
                    }`}
                  >
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold text-slate-900">{company.display_name}</span>
                        {isSelected && (
                          <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 bg-emerald-100/70 px-2 py-0.5 rounded-full">
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            Active
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500 font-mono">ID: {company.id}</div>
                    </div>

                    <div>
                      {isSelected ? (
                        <Button variant="outline" size="sm" disabled className="text-emerald-700 border-emerald-300">
                          Selected
                        </Button>
                      ) : (
                        <Button
                          variant="primary"
                          size="sm"
                          className="bg-teal-600 hover:bg-teal-700 text-white"
                          isLoading={selectMutation.isPending && selectMutation.variables === company.id}
                          disabled={selectMutation.isPending}
                          onClick={() => selectMutation.mutate(company.id)}
                        >
                          Select Company
                        </Button>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>

        {/* Modal Footer */}
        <div className="flex items-center justify-between pt-3 border-t border-slate-100 text-xs text-slate-500">
          <div className="flex items-center gap-1.5">
            <Layers className="w-3.5 h-3.5 text-teal-600" />
            <span>Activating a company sets this connection to Active status.</span>
          </div>
          <Button variant="outline" size="sm" onClick={onClose} disabled={selectMutation.isPending}>
            Close
          </Button>
        </div>
      </div>
    </Modal>
  )
}
