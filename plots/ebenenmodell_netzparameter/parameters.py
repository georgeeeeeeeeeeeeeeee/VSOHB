import pandas as pd


def get_parameter_list(pronet):
    """
    Ermittelt alle numerischen Parameter
    aus der ProNet-Tabelle.
    """

    parameter_liste = []

    for s in pronet.columns:

        try:

            test = pd.to_numeric(
                pronet[s]
                .astype(str)
                .str.replace(",", "."),
                errors="coerce"
            )

            if test.notna().sum() > 0:
                parameter_liste.append(s)

        except Exception:

            pass

    return parameter_liste