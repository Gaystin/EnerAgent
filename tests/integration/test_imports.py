def test_all_public_entry_modules_import() -> None:
    import main
    from eneragent.web import app

    assert callable(main.EnergyPlusWorkflow.run_optimization_loop)
    assert callable(app.main)
