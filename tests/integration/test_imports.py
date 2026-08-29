def test_all_public_entry_modules_import() -> None:
    import main
    from eneragent.batch import cases, cities, tasks
    from eneragent.web import app

    assert callable(main.EnergyPlusWorkflow.run_optimization_loop)
    assert callable(cases.main)
    assert callable(cities.main)
    assert callable(tasks.main)
    assert callable(app.main)
