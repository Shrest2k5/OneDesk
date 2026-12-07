import React from 'react'
import { integrationsApi } from '@/api/integrations'
import { StandardizedPartiesView } from '@/components/parties/StandardizedPartiesView'

export const OdooContactsPage: React.FC = () => (
  <StandardizedPartiesView
    product="erp"
    provider="odoo"
    title="Odoo Partners"
    description="Standardized contacts, customers and vendors from the connected Odoo instance."
    noConnectionTitle="No Odoo Connection Selected"
    noConnectionDescription="Connect an external Odoo ERP instance before viewing partners."
    emptyDescription="Synchronize the connected Odoo instance to retrieve partners."
    refresh={integrationsApi.refreshOdooContacts}
  />
)
