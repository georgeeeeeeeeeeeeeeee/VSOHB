
import plotly.colors as pc
import plotly.graph_objects as go


def create_parameter_traces(
        fig,
        parameter_daten,
        parameter_liste,
        n_farben=16):
    """
    Erzeugt sämtliche Scatter3D-Traces.
    """

    trace_index = {}

    for parameter in parameter_liste:

        trace_index[parameter] = []

        daten = parameter_daten[parameter]

        for klasse in range(n_farben):

            linie = daten["linien"][klasse]

            trace = go.Scatter3d(

                x=linie["x"],
                y=linie["y"],
                z=linie["z"],

                mode="lines",

                hoverinfo="text",

                text=linie["hover"],

                line=dict(

                    color=linie["farbe"],

                    width=0.0

                ),

                showlegend=False,

                visible=True

            )

            fig.add_trace(trace)

            trace_index[parameter].append(

                len(fig.data)-1

            )

    return trace_index