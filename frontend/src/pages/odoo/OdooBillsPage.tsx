import React from 'react'
import { StandardizedBillsView } from '@/components/bills/StandardizedBillsView'
import { integrationsApi } from '@/api/integrations'

export const OdooBillsPage: React.FC = () => (
  <StandardizedBillsView
    product="erp"
    provider="odoo"
    title="Odoo Vendor Bills"
    description="Standardized vendor bills from the connected Odoo instance."
    emptyDescription="Synchronize the connected Odoo instance to retrieve vendor bills."
    refresh={integrationsApi.refreshOdooBills}
  />
)
