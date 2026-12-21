# Reorder rules

Planning team, revision of 15 January 2025. Questions to Rosalind Achterby, Head of Planning.

These rules tell the planners when to order, how much, and who has to say yes. The system proposes orders overnight;
a planner looks at every proposal before it goes out.

## Classes

Every stock line has a class, set each quarter from the value it moves.

| Class | Share of lines | Reviewed | Service target | Safety stock |
|---|---|---|---|---|
| A | about 12 % | every working day | 98.5 % | 10 days of demand |
| B | about 28 % | Tuesdays | 96 % | 7 days of demand |
| C | the rest | first working day of the month | 92 % | 4 days of demand |

Chilled lines are the exception. Their safety stock is never more than 3 days of demand, whatever the class, because the
shelf life does not allow more.

## When to order

    reorder point = average daily demand x supplier lead time (working days) + safety stock

The average daily demand is taken from the stock table and covers the last 13 weeks. Safety stock in cases is the number
of days from the class table times the same average daily demand.

"Free stock" is what is on hand minus what is already allocated to customer orders. An order is proposed as soon as free
stock falls to the reorder point or below. Goods in transit are shown next to the proposal but are not counted in.

In November and December the demand of class A confectionery is multiplied by 1.35 before anything else is calculated. No
other product group gets an uplift; we tried it for tableware in 2022 and spent the spring looking at teapots.

## Lead times

Working days from order to receipt at our door, as agreed with the supplier.

| Supplier | Goods | Lead time |
|---|---|---|
| Oakhollow Preserves | jams, jellies, chutneys | 12 |
| Brindlecote Mills | flour, oats, baking mixes | 6 |
| Sundermoss Dairy | butter, cheese, cream | 2 |
| Tessaly Paper | napkins, towels, cartons | 18 |
| Marrowfen Oils | rapeseed oil, vinegar | 9 |
| Calderwisp Glass | tumblers, jars, carafes | 15 |
| Hexley & Daughters | tea, cocoa, confectionery | 8 |

Lead times are checked against actual receipts twice a year. A supplier that misses its lead time on more than one order
in five is talked to; Tessaly was, in October.

## Minimum orders

Order quantities are rounded up to full pallets and to the supplier's minimum.

- Oakhollow Preserves: 4 pallets, may be mixed
- Brindlecote Mills: 2 pallets
- Sundermoss Dairy: 1 pallet, daily delivery possible
- Tessaly Paper: 6 pallets
- Marrowfen Oils: 3 pallets
- Hexley & Daughters: 2 pallets, or carriage is charged

Small top-up orders below the minimum need a reason in the comment field. "Customer shouting" is not a reason.

## Who approves

| Order value | Approval |
|---|---|
| up to £7,500 | planner |
| above £7,500, up to £30,000 | Head of Planning |
| above £30,000 | Supply Chain Director, in writing |

The value is that of the whole order, not of the single line. Splitting an order to stay under a limit is noticed.

## Slow and dead stock

A line without movement for 180 days turns grey in the stock table. After 270 days it goes on the agenda of the clearance
meeting, which can sell it to staff, give it away or write it off. Seasonal goods are judged only after their season.

## Things people ask

- *Can I raise a class by hand?* Yes, for a quarter, with a comment. After that the calculation takes over again.
- *Does the order proposal know about promotions?* No. Sales sends a promotion sheet; key it in as extra demand.
- *What about new lines?* For the first 13 weeks use the buyer's estimate instead of the average.
