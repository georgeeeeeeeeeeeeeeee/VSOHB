from pathlib import Path
import csv, math
import numpy as np
import vtk

BASE = Path(__file__).resolve().parent
TERRAIN_FILE = BASE / "output" / "Terrain_M17_M22_20m_DGM1.csv"

# Deine bereits heruntergeladenen GeoSN-DOP-Kacheln
DOP_ROOT = Path.home() / "Downloads" / "DOP_RGB"
DOP_TILE_DIRS = [
    DOP_ROOT / "dop20rgb_33442_5700_2_sn_tiff",
    DOP_ROOT / "dop20rgb_33444_5700_2_sn_tiff",
]

MASTS = [
("M17",51.4623837144359,14.1904906121360,"single"),
("M18",51.4626509810308,14.1958833133406,"single"),
("M19",51.4629127018932,14.2011755369745,"double"),
("M20",51.4613953943178,14.2054583190205,"single"),
("M21",51.4601377999857,14.2108304572952,"single"),
("M22",51.4588765217781,14.2162169568598,"single")]

MAST_HEIGHTS = {
    "M17": 27.0, "M18": 31.0, "M19": 26.0,
    "M20": 32.0, "M21": 37.0, "M22": 37.0,
}
TOP_TRAVERSE_HEADROOM = 0.0
TRAVERSE_GAP = 2.74
# Abstände der 6 Seilaufhängungen entlang der unteren Traverse.
# Die Werte sind die fünf Zwischenabstände zwischen den sechs Seilen.
ATTACHMENT_GAPS_SINGLE = [4.55, 4.45, 8.10, 4.45, 4.55]
ATTACHMENT_GAPS_DOUBLE = [4.80, 7.80, 4.80, 7.80, 4.80]

def attachment_offsets(gaps):
    total = sum(gaps)
    pos = [-total / 2.0]
    for gap in gaps:
        pos.append(pos[-1] + gap)
    return pos

ATTACHMENT_OFFSETS_SINGLE = attachment_offsets(ATTACHMENT_GAPS_SINGLE)
ATTACHMENT_OFFSETS_DOUBLE = attachment_offsets(ATTACHMENT_GAPS_DOUBLE)

# M19 Bodenabspannung: zwei Planpunkte aus dem Lageplan
GROUND_LINE_POINT_1 = (444441.900, 5701661.852)
GROUND_LINE_POINT_2 = (444443.141, 5701625.238)
GROUND_PENETRATION_DEPTH = 2.0  # m unter Gelände

# Vorgegebene UTM-Koordinaten der Mastmittelpunkte (EPSG:25833).
# Diese Werte werden für die Geometrie direkt verwendet.
MAST_UTM = [
    (443763.907, 5701556.500),
    (444138.855, 5701582.096),
    (444506.813, 5701607.180),
    (444802.497, 5701435.203),
    (445174.192, 5701291.311),
    (445546.901, 5701147.026),
]

def utm(lat,lon):
    a=6378137.; e2=.0066943799901413165; k=.9996
    la=math.radians(lat); lo=math.radians(lon); lo0=math.radians(15)
    N=a/math.sqrt(1-e2*math.sin(la)**2); T=math.tan(la)**2
    C=e2/(1-e2)*math.cos(la)**2; A=math.cos(la)*(lo-lo0)
    M=a*((1-e2/4-3*e2**2/64-5*e2**3/256)*la
      -(3*e2/8+3*e2**2/32+45*e2**3/1024)*math.sin(2*la)
      +(15*e2**2/256+45*e2**3/1024)*math.sin(4*la)
      -(35*e2**3/3072)*math.sin(6*la))
    E=500000+k*N*(A+(1-T+C)*A**3/6+(5-18*T+T*T+72*C-58*e2/(1-e2))*A**5/120)
    Y=k*(M+N*math.tan(la)*(A**2/2+(5-T+9*C+4*C*C)*A**4/24+
      (61-58*T+T*T+600*C-330*e2/(1-e2))*A**6/720))
    return E,Y

def read_csv():
    with open(TERRAIN_FILE,encoding="utf-8-sig",newline="") as f:
        rows=list(csv.DictReader(f,delimiter=";"))
    keys=rows[0].keys()
    def key(cands,word):
        for c in cands:
            if c in keys:return c
        for k in keys:
            if word in k.lower():return k
    kx=key(["easting_25833","Easting_25833","easting","X"],"east")
    ky=key(["northing_25833","Northing_25833","northing","Y"],"north")
    kz=None
    for k in keys:
        if any(s in k.lower() for s in ("hoehe","höhe","height","elev")):
            kz=k;break
    if not (kx and ky and kz):
        raise RuntimeError(f"Terrain-Spalten nicht erkannt: {list(keys)}")
    vals=[]
    for r in rows:
        try:
            vals.append((float(r[kx].replace(",",".")),
                         float(r[ky].replace(",",".")),
                         float(r[kz].replace(",","."))))
        except: pass
    a=np.asarray(vals)
    x=np.unique(a[:,0]); y=np.unique(a[:,1]); z=np.full((len(y),len(x)),np.nan)
    ix={v:i for i,v in enumerate(x)}; iy={v:i for i,v in enumerate(y)}
    for xx,yy,zz in a:z[iy[yy],ix[xx]]=zz
    return x,y,z

def find_dop():
    files=[]
    for d in DOP_TILE_DIRS:
        if not d.exists():
            raise FileNotFoundError(f"DOP-Ordner fehlt:\n{d}")
        for p in d.iterdir():
            if p.suffix.lower() in (".tif",".tiff"):
                files.append(p)
    if len(files) < 2:
        raise FileNotFoundError(
            "Keine/zu wenige DOP-TIFFs gefunden. Erwartet werden die "
            "Kacheln 33442_5700 und 33444_5700."
        )
    return files

def make_texture(files, xmin, ymin, xmax, ymax):
    """Georeferenziertes DOP-Mosaik direkt aus den Original-TIFFs."""
    try:
        import rasterio
        from rasterio.merge import merge
    except ImportError:
        raise RuntimeError(
            "Für das lokale GeoSN-DOP wird rasterio benötigt.\n"
            "Einmal ausführen:\n"
            "python -m pip install rasterio"
        )

    srcs = [rasterio.open(str(fn)) for fn in files]
    try:
        # Die beiden 2-km-Kacheln werden anhand ihrer echten GeoTIFF-
        # Geotransformation zusammengeführt. Keine eigene Pixelverschiebung.
        mosaic, transform = merge(
            srcs,
            bounds=(xmin, ymin, xmax, ymax),
            indexes=[1, 2, 3],
            dtype="uint8"
        )
    finally:
        for s in srcs:
            s.close()

    if mosaic.size == 0:
        raise RuntimeError("DOP-Mosaik ist leer.")

    # tatsächliche Pixelauflösung und tatsächliche Ausdehnung
    resx = abs(float(transform.a))
    resy = abs(float(transform.e))
    height = mosaic.shape[1]
    width = mosaic.shape[2]

    actual_xmin = float(transform.c)
    actual_ymax = float(transform.f)
    actual_xmax = actual_xmin + width * float(transform.a)
    actual_ymin = actual_ymax + height * float(transform.e)

    print("DOP-Mosaik:")
    print("  X:", actual_xmin, "bis", actual_xmax)
    print("  Y:", actual_ymin, "bis", actual_ymax)
    print("  Pixel:", width, "x", height)
    print("  Auflösung:", resx, "x", resy, "m")

    # VTK ImageData: Zeile 0 entspricht dem nördlichen Bildrand.
    img = vtk.vtkImageData()
    img.SetDimensions(width, height, 1)
    img.AllocateScalars(vtk.VTK_UNSIGNED_CHAR, 3)

    data = img.GetPointData().GetScalars()

    # rasterio: [band,row,col]
    # VTK: PointId entspricht x + y*width.
    rgb = np.transpose(mosaic, (1, 2, 0)).reshape(-1, 3)
    for i, p in enumerate(rgb):
        data.SetTuple3(i, int(p[0]), int(p[1]), int(p[2]))

    return img, (actual_xmin, actual_ymin, actual_xmax, actual_ymax)

def sphere_actor(p, radius, color):
    src=vtk.vtkSphereSource()
    src.SetCenter(float(p[0]),float(p[1]),float(p[2]))
    src.SetRadius(float(radius))
    src.SetThetaResolution(12)
    src.SetPhiResolution(8)
    src.Update()
    mapper=vtk.vtkPolyDataMapper()
    mapper.SetInputConnection(src.GetOutputPort())
    actor=vtk.vtkActor()
    actor.SetMapper(mapper)
    actor.GetProperty().SetColor(*color)
    return actor


def actor_line(P,color,width):
    pts=vtk.vtkPoints()
    for p in P:pts.InsertNextPoint(*p)
    ids=vtk.vtkIdList()
    for i in range(len(P)):ids.InsertNextId(i)
    ca=vtk.vtkCellArray();ca.InsertNextCell(ids)
    pd=vtk.vtkPolyData();pd.SetPoints(pts);pd.SetLines(ca)
    m=vtk.vtkPolyDataMapper();m.SetInputData(pd)
    a=vtk.vtkActor();a.SetMapper(m);a.GetProperty().SetColor(*color);a.GetProperty().SetLineWidth(width)
    return a

def label(s,p):
    a=vtk.vtkBillboardTextActor3D();a.SetInput(s);a.SetPosition(*p);a.SetScale(.8)
    a.GetTextProperty().SetColor(1,1,1);a.GetTextProperty().SetBold(True)
    return a

def catenary(a, b, sag=3.0, n=120):
    """Numerisch robuste Leiterkurve mit exakt definierten Endpunkten.

    Die XY-Projektion ist die direkte Verbindung der beiden Aufhängepunkte.
    In Z wird eine parabolische Näherung der Kettenlinie verwendet:
        z = lineare Verbindung - 4*sag*t*(1-t)

    Dadurch:
    - Endpunkte bleiben exakt auf den Traversen.
    - Der Durchhang in Feldmitte beträgt exakt 'sag'.
    - Kein cosh-Overflow auch bei langen Feldern.
    """
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)

    t = np.linspace(0.0, 1.0, n)
    p = a[None, :] + t[:, None] * (b - a)[None, :]

    # Robuste Kettenlinien-Näherung.
    # Der Faktor 4 sorgt für exakt sag Meter Durchhang in der Mitte.
    if sag > 0.0:
        p[:, 2] -= 4.0 * float(sag) * t * (1.0 - t)

    # Sicherheitsprüfung: niemals NaN/Inf an VTK weitergeben.
    if not np.isfinite(p).all():
        raise RuntimeError(
            f"Ungültige Seilkoordinaten: a={a}, b={b}, sag={sag}"
        )

    # Endpunkte nochmals exakt setzen.
    p[0] = a
    p[-1] = b

    return [tuple(q) for q in p]

def main():
    X,Y,Z=read_csv()
    # Für die Modellgeometrie werden die vorgegebenen UTM-Koordinaten
    # direkt verwendet. Damit liegt jeder Mastmittelpunkt exakt auf
    # seinem Sollpunkt; keine WGS84-Rückrechnung erzeugt einen Offset.
    coords=MAST_UTM
    e0,n0=coords[0]
    mx=np.array([e-e0 for e,n in coords]);my=np.array([n-n0 for e,n in coords])

    # Kontrollausgabe der Mastmittelpunkte
    print("Mastmittelpunkte EPSG:25833:")
    for (name,_,_,_), (e,n) in zip(MASTS, coords):
        print(f"  {name}: E={e:.3f}  N={n:.3f}")
    zref=float(np.nanmin(Z));TX=X-e0;TY=Y-n0;TZ=Z-zref

    def h(e,n):
        return float(Z[np.abs(Y-n).argmin(),np.abs(X-e).argmin()]-zref)
    mz=[h(e,n) for e,n in coords]

    # M19-Abspannung:
    # Seilrichtung ist die Verlängerung der Flucht M20 -> M19 -> M18.
    # Die beiden Planpunkte definieren die ungefähre Lage der Bodenanker.
    m19_abs=np.array(MAST_UTM[2],dtype=float)
    m18_abs=np.array(MAST_UTM[1],dtype=float)
    route_abs=m18_abs-m19_abs
    route_abs=route_abs/np.linalg.norm(route_abs)
    transverse_abs=np.array([-route_abs[1],route_abs[0]])

    plan_mid_abs=(
        np.array(GROUND_LINE_POINT_1,dtype=float)
        +np.array(GROUND_LINE_POINT_2,dtype=float)
    )/2.0

    def terrain_abs(e,n):
        return float(Z[np.abs(Y-n).argmin(),np.abs(X-e).argmin()])

    ren=vtk.vtkRenderer();ren.SetBackground(.06,.08,.11)

    # Terrain
    pts=vtk.vtkPoints()
    for j,y in enumerate(TY):
        for i,x in enumerate(TX):
            pts.InsertNextPoint(float(x),float(y),float(TZ[j,i]))
    cells=vtk.vtkCellArray();nx=len(TX)
    for j in range(len(TY)-1):
        for i in range(nx-1):
            q=vtk.vtkQuad()
            q.GetPointIds().SetId(0,j*nx+i);q.GetPointIds().SetId(1,j*nx+i+1)
            q.GetPointIds().SetId(2,(j+1)*nx+i+1);q.GetPointIds().SetId(3,(j+1)*nx+i)
            cells.InsertNextCell(q)

    pd=vtk.vtkPolyData();pd.SetPoints(pts);pd.SetPolys(cells)

    # DOP direkt aus den beiden GeoTIFFs
    files=find_dop()
    print("DOP gefunden:")
    for f in files: print(" ",f)

    # Modellbereich plus kleiner Rand
    dop_xmin=float(X.min()); dop_xmax=float(X.max())
    dop_ymin=float(Y.min()); dop_ymax=float(Y.max())
    image,dop_bounds=make_texture(
        files,dop_xmin,dop_ymin,dop_xmax,dop_ymax
    )

    # Texturkoordinaten aus der ECHTEN DOP-Georeferenz.
    dx=dop_bounds[2]-dop_bounds[0]
    dy=dop_bounds[3]-dop_bounds[1]

    tc=vtk.vtkFloatArray()
    tc.SetNumberOfComponents(2)
    tc.SetName("TextureCoordinates")

    for j,yv in enumerate(TY):
        world_y=float(yv+n0)
        # VTK-Texture: v=1 entspricht dem nördlichen Bildrand.
        v=1.0-(world_y-dop_bounds[1])/dy
        for i,xv in enumerate(TX):
            world_x=float(xv+e0)
            u=(world_x-dop_bounds[0])/dx
            tc.InsertNextTuple2(u,v)

    pd.GetPointData().SetTCoords(tc)

    mm=vtk.vtkPolyDataMapper();mm.SetInputData(pd)
    ta=vtk.vtkActor();ta.SetMapper(mm)
    tex=vtk.vtkTexture();tex.SetInputData(image);tex.InterpolateOn()
    ta.SetTexture(tex);ta.GetProperty().SetOpacity(.96)
    ren.AddActor(ta)

    # ---------------------------------------------------------------
    # Masten und Traversen
    # ---------------------------------------------------------------
    # WICHTIG:
    # Die Mastspitze ist gleichzeitig die obere Traverse.
    # Es gibt KEINE 1-m-Spitze oberhalb der oberen Traverse.
    #
    # Die Traverse jedes Mastes liegt auf der Winkelhalbierenden aus
    # ankommendem und abgehendem Spannfeld. Genau diese lokale Richtung
    # wird anschließend auch für die sechs Seilaufhängungen verwendet.
    mast_basis=[]

    for i,(name,_,_,typ) in enumerate(MASTS):
        if i == 0:
            d_prev=np.array([mx[1]-mx[0],my[1]-my[0]],dtype=float)
        else:
            d_prev=np.array([mx[i]-mx[i-1],my[i]-my[i-1]],dtype=float)

        if i == len(MASTS)-1:
            d_next=np.array([mx[i]-mx[i-1],my[i]-my[i-1]],dtype=float)
        else:
            d_next=np.array([mx[i+1]-mx[i],my[i+1]-my[i]],dtype=float)

        d_prev /= np.linalg.norm(d_prev)
        d_next /= np.linalg.norm(d_next)

        if i == 0:
            route_axis=d_next
        elif i == len(MASTS)-1:
            route_axis=d_prev
        else:
            # Winkelhalbierende der beiden Spannfeldrichtungen
            bisector=d_prev+d_next
            if np.linalg.norm(bisector) < 1e-9:
                bisector=d_next
            route_axis=bisector/np.linalg.norm(bisector)

        # Traverse-Richtung quer zur Winkelhalbierenden
        transverse=np.array([-route_axis[1],route_axis[0]])
        mast_basis.append((route_axis,transverse))

        mast_height=MAST_HEIGHTS[name]

        # KEINE Mastspitze oberhalb der oberen Traverse
        top_traverse_z=mz[i]+mast_height
        lower_traverse_z=top_traverse_z-TRAVERSE_GAP

        # Mastfüße / Mastkörper
        ux,uy=route_axis
        vx,vy=transverse

        centers=[-3.0,3.0] if typ=="double" else [0.0]

        for c in centers:
            cx=mx[i]+c*vx
            cy=my[i]+c*vy
            b=1.6
            t=.5

            base=[
                (cx-b*ux-b*vx,cy-b*uy-b*vy,mz[i]),
                (cx+b*ux-b*vx,cy+b*uy-b*vy,mz[i]),
                (cx+b*ux+b*vx,cy+b*uy+b*vy,mz[i]),
                (cx-b*ux+b*vx,cy-b*uy+b*vy,mz[i])
            ]

            top=[
                (cx-t*ux-t*vx,cy-t*uy-t*vy,mz[i]+mast_height),
                (cx+t*ux-t*vx,cy+t*uy-t*vy,mz[i]+mast_height),
                (cx+t*ux+t*vx,cy+t*uy+t*vy,mz[i]+mast_height),
                (cx-t*ux+t*vx,cy-t*uy+t*vy,mz[i]+mast_height)
            ]

            for j in range(4):
                ren.AddActor(actor_line([base[j],top[j]],(.9,.9,.9),4))
            ren.AddActor(actor_line(base+[base[0]],(.9,.9,.9),3))
            ren.AddActor(actor_line(top+[top[0]],(.9,.9,.9),3))

        # Untere Traverse
        ren.AddActor(actor_line(
            [(mx[i]-16*vx,my[i]-16*vy,lower_traverse_z),
             (mx[i]+16*vx,my[i]+16*vy,lower_traverse_z)],
            (.95,.95,.95),5
        ))

        # Obere Traverse – exakt auf Mastoberkante
        ren.AddActor(actor_line(
            [(mx[i]-12*vx,my[i]-12*vy,top_traverse_z),
             (mx[i]+12*vx,my[i]+12*vy,top_traverse_z)],
            (.95,.95,.95),5
        ))

        ren.AddActor(label(
            name,
            (mx[i],my[i],mz[i]+mast_height+1.0)
        ))

        # Kontrollkreuz Mastmittelpunkt
        ren.AddActor(actor_line(
            [(mx[i]-0.8,my[i],mz[i]+0.15),
             (mx[i]+0.8,my[i],mz[i]+0.15)],
            (1.0,0.15,0.15),2
        ))
        ren.AddActor(actor_line(
            [(mx[i],my[i]-0.8,mz[i]+0.15),
             (mx[i],my[i]+0.8,mz[i]+0.15)],
            (1.0,0.15,0.15),2
        ))

    # ---------------------------------------------------------------
    # 6 Leiterseile pro Spannfeld
    # ---------------------------------------------------------------
    # Jeder Endpunkt wird aus dem ATTACHMENT_OFFSET des jeweiligen
    # Mastes und dessen echter Traverse-Richtung berechnet.
    # Dadurch liegt jeder Endpunkt exakt auf der Traverse.
    for f in range(5):
        basis_a=mast_basis[f]
        basis_b=mast_basis[f+1]

        transverse_a=basis_a[1]
        transverse_b=basis_b[1]

        mast_a_name=MASTS[f][0]
        mast_b_name=MASTS[f+1][0]

        lower_a=(
            mz[f]+MAST_HEIGHTS[mast_a_name]
            -TRAVERSE_GAP
        )
        lower_b=(
            mz[f+1]+MAST_HEIGHTS[mast_b_name]
            -TRAVERSE_GAP
        )

        offsets_a=(
            ATTACHMENT_OFFSETS_DOUBLE
            if MASTS[f][3]=="double"
            else ATTACHMENT_OFFSETS_SINGLE
        )
        offsets_b=(
            ATTACHMENT_OFFSETS_DOUBLE
            if MASTS[f+1][3]=="double"
            else ATTACHMENT_OFFSETS_SINGLE
        )

        for c in range(6):
            off_a=offsets_a[c]
            off_b=offsets_b[c]

            # EXAKT auf der unteren Traverse
            a_xy=np.array([mx[f],my[f]])+off_a*transverse_a
            b_xy=np.array([mx[f+1],my[f+1]])+off_b*transverse_b

            a=(float(a_xy[0]),float(a_xy[1]),float(lower_a))
            b=(float(b_xy[0]),float(b_xy[1]),float(lower_b))

            ren.AddActor(
                actor_line(
                    catenary(a,b,sag=3.0,n=120),
                    (.82,.82,.82),4
                )
            )

    # ---------------------------------------------------------------
    # M19: sechs Abspannseile zum Boden
    # ---------------------------------------------------------------
    # Jeder der sechs Aufhängepunkte wird in der Draufsicht exakt in der
    # Richtung der Geraden M20 -> M19 verlängert. Der Schnittpunkt dieser
    # Geraden mit der roten Plan-Geraden ist der jeweilige Bodenpunkt.
    #
    # Ergebnis:
    #   - alle sechs Abspannseile sind in Draufsicht parallel
    #   - sie kreuzen sich nicht
    #   - jeder Durchstoßpunkt liegt exakt auf der roten Geraden
    #   - die Zuordnung zum jeweiligen M19-Traversenpunkt bleibt erhalten

    m19_local=np.array([mx[2],my[2]],dtype=float)
    transverse_local=mast_basis[2][1]

    # Richtung M19 -> M18 bzw. parallel zur Geraden M20-M19.
    # Für die Gerade ist die Richtung unerheblich; der Schnitt wird
    # numerisch über die beiden Geraden bestimmt.
    route_abs=np.array(MAST_UTM[2],dtype=float)-np.array(MAST_UTM[3],dtype=float)
    route_abs=route_abs/np.linalg.norm(route_abs)

    # Rote Plan-Geradenrichtung
    ground_p1=np.array(GROUND_LINE_POINT_1,dtype=float)
    ground_p2=np.array(GROUND_LINE_POINT_2,dtype=float)
    ground_dir=ground_p2-ground_p1
    ground_dir=ground_dir/np.linalg.norm(ground_dir)

    # Lokale 2D-Richtungen
    route_local=route_abs.copy()
    ground_dir_local=ground_dir.copy()

    def line_intersection(p, d, q, e):
        """Schnitt p+s*d = q+t*e in 2D."""
        A=np.column_stack((d,-e))
        det=np.linalg.det(A)
        if abs(det)<1e-10:
            raise RuntimeError("Abspannrichtung und Bodenlinie sind parallel.")
        s,t=np.linalg.solve(A,q-p)
        return p+s*d, float(s), float(t)

    m19_offsets=ATTACHMENT_OFFSETS_DOUBLE
    m19_lower_z=(
        mz[2]+MAST_HEIGHTS["M19"]-TRAVERSE_GAP
    )

    # Die sechs Punkte der M19-Untertraverse.
    top_points=[]
    for off in m19_offsets:
        xy=m19_local+off*transverse_local
        top_points.append(
            np.array([xy[0],xy[1],m19_lower_z],dtype=float)
        )

    for c,top in enumerate(top_points):
        # Absolute Position des oberen Aufhängepunktes
        top_abs=np.array([
            top[0]+e0,
            top[1]+n0
        ])

        # Gerade durch den Aufhängepunkt parallel M20-M19
        ground_abs,s_line,t_line=line_intersection(
            top_abs,
            route_local,
            ground_p1,
            ground_dir_local
        )

        # Kontrolle: Durchstoßpunkt muss auf dem definierten
        # roten Geradenabschnitt liegen.
        if t_line < -1e-6 or t_line > 1.000001:
            print(
                f"Warnung M19-Abspannung {c+1}: "
                f"Durchstoßpunkt außerhalb der Planlinie, t={t_line:.6f}"
            )

        ground_e=float(ground_abs[0])
        ground_n=float(ground_abs[1])

        # Der eigentliche Durchstoßpunkt liegt EXAKT auf dem DGM
        # und damit auch sichtbar auf der roten Plan-Geraden.
        surface_z=terrain_abs(ground_e,ground_n)-zref+0.03

        ground_surface=(
            ground_e-e0,
            ground_n-n0,
            surface_z
        )

        # Exakte Verbindung von der Traverse bis zum tatsächlichen
        # Geländedurchstoßpunkt.
        ren.AddActor(
            actor_line(
                catenary(
                    top,
                    ground_surface,
                    sag=1.0,
                    n=100
                ),
                (.72,.72,.72),
                4
            )
        )

        # Erst AB dem Durchstoßpunkt geht das Seil 2 m unter das Gelände.
        below=(
            ground_surface[0],
            ground_surface[1],
            ground_surface[2]-GROUND_PENETRATION_DEPTH
        )
        ren.AddActor(
            actor_line(
                [ground_surface,below],
                (.72,.72,.72),
                4
            )
        )

        # Roter Kontrollpunkt exakt am Durchstoßpunkt.
        ren.AddActor(
            sphere_actor(
                ground_surface,
                0.35,
                (1.0,.05,.05)
            )
        )

    # Rote Kontrollgerade aus den beiden vorgegebenen Planpunkten
    red1=(
        GROUND_LINE_POINT_1[0]-e0,
        GROUND_LINE_POINT_1[1]-n0,
        terrain_abs(*GROUND_LINE_POINT_1)-zref+0.03
    )
    red2=(
        GROUND_LINE_POINT_2[0]-e0,
        GROUND_LINE_POINT_2[1]-n0,
        terrain_abs(*GROUND_LINE_POINT_2)-zref+0.03
    )
    ren.AddActor(
        actor_line(
            [red1,red2],
            (1.0,.05,.05),
            3
        )
    )

    ren.AddActor(label(
        "M19 Bodenabspannung",
        (mx[2],my[2],mz[2]+MAST_HEIGHTS["M19"]+2.0)
    ))

    ren.AddActor(label("GeoSN DOP RGB + DGM1",(mx[0],my[0],max(mz)+1)))

    ren.ResetCamera()
    cam=ren.GetActiveCamera()
    cam.Azimuth(-35)
    cam.Elevation(-20)
    ren.ResetCameraClippingRange()

    # Zusätzlicher 2D-Lageplan mit EPSG:25833, Winkeln α/β/γ/δ
    # und Koordinatentabelle in einem separaten Fenster.
    try:
        import subprocess, sys
        plan_file=BASE / "Abspannung_Plan_EPSG25833.py"
        if plan_file.exists():
            subprocess.Popen([sys.executable, str(plan_file)])
        else:
            print("2D-Lageplan nicht gefunden:", plan_file)
    except Exception as exc:
        print("2D-Lageplan konnte nicht gestartet werden:", exc)

    rw=vtk.vtkRenderWindow();rw.AddRenderer(ren);rw.SetSize(1500,900)
    rw.SetWindowName("GProfi – Abspannung M17–M22 – DGM1 + GeoSN DOP")
    ir=vtk.vtkRenderWindowInteractor();ir.SetRenderWindow(rw)
    ir.SetInteractorStyle(vtk.vtkInteractorStyleTrackballCamera())
    rw.Render();ir.Initialize();ir.Start()

if __name__=="__main__":
    main()
