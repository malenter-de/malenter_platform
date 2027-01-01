# Voter transitions: can they be estimated here? (January 2027)

The ballot is secret: nobody counts who changed from one party to another.
This note answers the question that the
[elections note](elections-2026-12.md#voter-transitions-what-can-be-known)
left open: is an estimate from the results of the polling districts good
enough to be shown?

**Answer: no.** Against an official table, the best method finds the large
movements and misses single cells of the small parties by up to 12 points. It also
states "nobody" where there were thousands. The portal keeps to what two
official results say exactly: gains and losses.

## The test

The two votes of one federal ballot paper are a transition whose true table
is known: the representative election statistics count how first and second
votes were combined. Schleswig-Holstein printed that table for 2002 and 2005
([B VII 1-6/2002, table 4](https://www.statistischebibliothek.de/mir/servlets/MCRFileNodeServlet/SHHeft_derivate_00007672/B_VII_1_6_2002.pdf),
[B VII 1-6/2005, table 4](https://www.statistischebibliothek.de/mir/servlets/MCRFileNodeServlet/SHHeft_derivate_00007673/B_VII_1_6_2005_S.pdf);
a sample, projected to all voters).

Each method got only the totals of the districts, 2,981 in 2002 and 2,932 in
2005, and had to say how the votes were combined. Measured is the share of
voters it puts into a wrong cell of the table.

| Method | 2002 | 2005 |
|---|---|---|
| No districts, only the state's totals: as many as possible vote for one party twice | 13.5 % | 14.9 % |
| `lphom` (linear programming) | 8.4 % | 8.1 % |
| Expectation maximisation with proportional fitting | 7.1 % | 7.2 % |
| `nslphom` (the same linear programme, adjusted in every district) | 6.9 % | 6.4 % |

In 2005, about 22 of 100 voters did not give both votes to the same party. An
error of 6.4 of 100 is small beside all voters and large beside those the
question is about.

What `nslphom` says of second-vote voters in 2005, and what was true:

| Of 100 second-vote voters of | gave their first vote to | Estimate | Official |
|---|---|---|---|
| CDU | CDU | 96 | 94 |
| SPD | SPD | 98 | 92 |
| FDP | CDU | 72 | 67 |
| FDP | SPD | 0 | 7 |
| GRÜNE | SPD | 54 | 66 |
| GRÜNE | GRÜNE | 40 | 28 |
| GRÜNE | CDU | 0 | 4 |
| DIE LINKE. | SPD | 24 | 33 |

The zero for FDP and SPD stands for 11,500 people.

## Fewer districts

Random districts of the state, drawn 20 times, `nslphom`, mean and range of
the error:

| Districts | 2002 | 2005 |
|---|---|---|
| 259 (as many as the district of Ostholstein has) | 7.1 % (5.5–8.5) | 6.8 % (5.5–7.6) |
| 50 | 7.7 % (5.6–10.2) | 7.0 % (5.5–8.2) |
| 16 (as many as Malente has) | 8.7 % (5.0–11.5) | 9.7 % (6.2–14.3) |

With sixteen districts an estimate can come out nearly as wrong as a guess from
the totals alone, and nothing in the result shows whether it did. Neighbouring districts
resemble each other more than random ones do, so a real municipality gives
the method less to work with than this table suggests.

## Why real transitions are harder

In the test the same people cast both votes at the same moment. Between two
elections people move, die and come of age, non-voters join or stay away,
districts are cut anew, and postal votes are counted in other districts than
the voters live in. The errors above are therefore the least to expect.

## What follows

- No estimate for a municipality, and none for the district: it would print
  small movements that are not there and hide some that are.
- Gains and losses stay, for the municipality and every place, with the
  sentence that they do not say who went where.
- The published analyses for state and federation stay linked.
- To be asked again if the returning officers publish a transition table, or
  a method passes this test within about two points for every party.

How it was computed: `lphom` and `nslphom` after
[Pavía and Romero (2023)](https://ddd.uab.cat/pub/sort/sort_a2023v47n1/sort_a2023v47n1p151.pdf),
written anew and solved with HiGHS; the districts from the files of the
Federal Returning Officer (2002) and of the statistical office (2005),
polling and postal districts alike. The printed table has DIE LINKE. as a row
of its own only in 2005.
