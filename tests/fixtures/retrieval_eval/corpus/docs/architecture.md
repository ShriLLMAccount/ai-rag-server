# Architecture

FleetDesk has four modules. Billing computes invoices. When an invoice is created, the billing module places a
job on the queue; the queue worker renders the invoice message and hands it to the notification module, which
sends the e-mail through the SMTP relay. Authentication is independent of the other modules and only exposes
the session store to the web layer.
