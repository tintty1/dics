import argparse


def recovery_percent(B, P0, x, a, fee, target_profit, N):
    # price levels
    prices = [P0 * (1 - x) ** n for n in range(1, N + 1)]

    # BTC accumulation
    btc_total = 0.0
    for p in prices:
        btc_total += (a * B * (1 - fee)) / p

    # total cost
    cost_total = N * a * B

    # required gross sell value
    sell_gross = (cost_total + target_profit * B) / (1 - fee)

    # recovery price
    Pr = sell_gross / btc_total

    # recovery % from last entry
    PN = prices[-1]
    recovery = (Pr / PN - 1) * 100

    return recovery, Pr, PN


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--balance", type=float, default=1000)
    parser.add_argument("--price", type=float, default=50000)
    parser.add_argument("--drop", type=float, default=0.05)
    parser.add_argument("--alloc", type=float, default=0.1)
    parser.add_argument("--fee", type=float, default=0.001)
    parser.add_argument("--profit", type=float, default=0.002)
    parser.add_argument("--levels", type=int, default=5)

    args = parser.parse_args()

    for n in range(1, args.levels + 1):
        rec, pr, pn = recovery_percent(
            B=args.balance,
            P0=args.price,
            x=args.drop,
            a=args.alloc,
            fee=args.fee,
            target_profit=args.profit,
            N=n,
        )

        print(
            f"Level {n}: "
            f"last_price={pn:.2f}, "
            f"recovery={rec:.3f}%, "
            f"target_price={pr:.2f}"
        )


if __name__ == "__main__":
    main()
