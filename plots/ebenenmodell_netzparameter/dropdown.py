def create_dropdown():
    pass

    rand = max(dx, dy) * 0.05
    # =========================================================
    # Dropdown
    # =========================================================

    buttons = []

    for parameter in parameter_liste:

        args = {
            "line.width": []
        }

        for p in parameter_liste:

            breite = 3 if p == parameter else 0

            n = len(parameter_traces[p]["traces"]) - 1

            for _ in range(n):

                args["line.width"].append(breite)

        buttons.append(

            dict(

                label=parameter,

                method="restyle",

                args=[
                    args,
                    sum(
                        (
                            parameter_traces[p]["traces"][:-1]
                            for p in parameter_liste
                        ),
                        []
                    )

                ]

            )

        )

    # =========================================================
    # Layout
    # =========================================================

    fig.update_layout(

        updatemenus=[

            dict(

                type="dropdown",

                direction="down",

                x=0.01,

                y=1.08,

                xanchor="left",

                yanchor="top",

                showactive=True,

                buttons=buttons

            )

        ],

        title=dict(

            text=f"3D-Ebenenmodell Stromnetz – {parameter_liste[0]}",

            x=0.5,

            font=dict(size=24)

        ),

        margin=dict(
            l=0,
            r=0,
            t=50,
            b=0
        ),

        paper_bgcolor="white",

        plot_bgcolor="white",

        showlegend=False,

        scene=dict(

            aspectmode="manual",

            aspectratio=dict(
                x=1,
                y=1,
                z=0.25
            ),

            dragmode="orbit",

            xaxis=dict(

                title="",

                visible=False,

                range=[
                    xmin-rand,
                    xmax+rand
                ]

            ),

            yaxis=dict(

                title="",

                visible=False,

                range=[
                    ymin-rand,
                    ymax+rand
                ]

            ),

            zaxis=dict(

                title="",

                visible=False,

                range=[
                    -2,
                    Z380+5
                ]

            ),

            camera=dict(

                eye=dict(

                    x=1.6,

                    y=-1.6,

                    z=0.9

                )

            )

        )

    )

def create_dropdown(
        fig,
        parameter_liste,
        trace_index,
        n_farben):
    """
    Erzeugt das Dropdown-Menü zum Umschalten
    der Netzparameter.
    """

    buttons = []

    for parameter in parameter_liste:

        widths = [0.0] * len(fig.data)

        for idx in trace_index[parameter]:
            widths[idx] = 3.0

        buttons.append(

            dict(

                label=parameter,

                method="restyle",

                args=[

                    {
                        "line.width": widths
                    }

                ]

            )

        )

    fig.update_layout(

        updatemenus=[

            dict(

                type="dropdown",

                direction="down",

                x=0.01,

                y=1.02,

                showactive=True,

                buttons=buttons

            )

        ]

    )