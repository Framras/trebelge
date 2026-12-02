# Copyright (c) 2019, Framras AS-Izmir and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from trebelge.direct import validate_direct
from trebelge.integrators import validate_integrator
from trebelge.portal import warn_portal_prefix
from trebelge.series import validate_series
from trebelge.signing import validate_signing


class TRGIBeBelgeCompanySettings(Document):
    def validate(self):
        validate_series(self)
        validate_integrator(self)
        warn_portal_prefix(self)
        validate_signing(self)
        validate_direct(self)
