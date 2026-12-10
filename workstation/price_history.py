"""Command-line entry point for FMP price history."""
from .market_data.price_history import DATABASE, fmp_history, load_benchmark_closes, main, trading_days


if __name__ == "__main__":
    main()
