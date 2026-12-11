# Prize API

Internal, server-to-server API for eBird challenge lucky draws. The singaporebirds.com
app runs the draw and the claim page; the shop lists merchandise that can be given as a
prize and records each prize as a $0 order that takes the item out of stock.

Code: `apps/api/views/prizes.py` (HTTP), `apps/order/prizes.py` (logic),
`apps/order/models.py` `PrizeOrder`, tests in `apps/api/tests/test_prize_api.py`.

## Configuration

| Env var | Meaning |
| --- | --- |
| `PRIZE_API_TOKEN` | Shared secret. Read into the Django setting of the same name. Empty or unset → every endpoint returns `503 {"error": "not_configured"}`. |

## Authentication

Every request needs `Authorization: Bearer <PRIZE_API_TOKEN>` (compared in constant
time). Missing or wrong token → `401 {"error": "unauthorized"}`. Session and JWT
authentication are not used on these endpoints, so there is no CSRF check.

## Endpoints

All paths are under `https://shop.birdsociety.sg/api/v1`.

### `GET /prizes/stock`

```json
{"items": [
  {"product_id": 52, "title": "Common Kingfisher Shirt (Ash Grey Cotton) – M",
   "parent_title": "Common Kingfisher Shirt (Ash Grey Cotton)", "variant": "M",
   "image_url": "https://shop.birdsociety.sg/media/cache/…jpg", "available": 3}
]}
```

- `product_id` is the purchasable product: the variant (child) for products with sizes,
  otherwise the product itself. Pass it to `POST /prizes/orders`.
- `title` is a full display name (`"<parent> – <variant>"` for variants); `variant` is the
  variant's attribute values (e.g. size), `null` for standalone products.
- `image_url` is the product's first image (the parent's for variants without their
  own), a 648px thumbnail as on the storefront, or `null`.
- `available` is the storefront's purchasable stock: `num_in_stock - num_allocated` of
  the product's stock record. Items with `available` 0 are left out.
- Only public, physical merchandise is listed: the product (or, for a variant, its parent)
  is public, and its product class has *requires shipping* and *track stock* switched on
  and is not named like a ticket, event, registration, donation, bundle, voucher, gift
  card, membership, digital item, download or subscription. Parent products are never
  listed (only their variants).

### `POST /prizes/orders`

```json
{"reference": "ebird-challenge:obd-2026:obsr123",
 "product_id": 52,
 "recipient": {"name": "Tan Ah Kow", "line1": "Blk 123 Bird Street #04-56", "line2": "",
               "postcode": "123456", "phone": "91234567", "email": "winner@example.com"},
 "note": "OBD 2026 draw"}
```

| Response | When |
| --- | --- |
| `201 {"order_number": "P7K2QD", "product_title": "…"}` | Order placed. |
| `200` (same body) | `reference` was used before: the existing order is returned, nothing else changes (even if the item is now out of stock, or a different `product_id` is sent). |
| `409 {"error": "out_of_stock"}` | Nothing left to give. |
| `400 {"error": "invalid_product", "detail": "…"}` | Unknown product, or not eligible (see stock rules above). |
| `400 {"error": "invalid_request", "fields": {…}}` | Payload errors, per field (DRF error format; recipient errors nested under `recipient`). |

Field rules: `reference` 1–64 chars (stored with a unique constraint, so repeats and
concurrent calls are safe); `postcode` exactly 6 digits; `phone` may be `""`, otherwise a
valid number (Singapore assumed when there is no country code; stored as E.164);
`line2` and `note` may be `""`.

The order:

- quantity 1, line prices, shipping and total all $0.00; status `No payment needed`;
- order number `P` + 5 characters (shown to staff as `MER-Pxxxxx`);
- guest order (no user account), guest email = recipient email;
- shipping address = recipient, country Singapore; shipping method `Prize (posted)`;
- payment source of type `Prize` ($0.00, reference = the API `reference`);
- order note `eBird challenge prize: <note> [ref: <reference>]`;
- placed with Oscar's `OrderCreator`, so stock is allocated exactly as for a storefront
  order (`num_allocated` + 1, available stock − 1);
- no emails are sent by the shop, and prize orders are excluded from the analytics
  dashboard, sales report/periods, order statistics, "popular products", and dashboard
  bulk (collection info) emails. They never appear on cash remittance statements (those
  list cash-paid orders only).

### `POST /prizes/orders/<order_number>/dispatched`

Marks the prize as posted → `200 {"order_number": "P7K2QD", "status": "Collected"}`.

This is the same status change as setting an order to `Collected` in the dashboard
(`apps/order/processing.py`): it records the shipping event and consumes the stock
allocation (`num_in_stock` − 1, `num_allocated` − 1). Calling it again returns 200 and
changes nothing. `404 {"error": "not_found"}` if the number is not a prize order;
`409 {"error": "invalid_status", …}` if the order can no longer move to `Collected`
(e.g. it was cancelled in the dashboard).
