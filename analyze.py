"""Yokoze canopy & screening-level tree shade analysis. Run from repo root."""
from pathlib import Path
from datetime import datetime, timezone
import json, math, time, sys
import numpy as np
import requests
import rasterio
from rasterio.features import geometry_mask, rasterize
from rasterio.windows import from_bounds, Window, transform as window_transform
from rasterio.warp import reproject, transform_bounds, Resampling
from rasterio.transform import from_origin
from rasterio.shutil import copy as rio_copy
from shapely.geometry import shape, mapping, LineString
from shapely.ops import transform as shp_transform, unary_union, substring
from shapely import make_valid
from pyproj import Transformer, Proj
from PIL import Image
import pandas as pd
import pvlib

RAW=Path("data/raw"); OUT=Path("data/processed"); WEB=Path("docs/data")
for p in (RAW/"chm", OUT, WEB): p.mkdir(parents=True, exist_ok=True)
CRS="EPSG:6677"; LL="EPSG:4326"; WM="EPSG:3857"
RES=2.0; BUFFER=5.0; THRESHOLD=2.0; SEG=100.0; HALO=300.0
NODATA=-9999.0
BOUNDARY="https://geoshape.ex.nii.ac.jp/city/geojson/20230101/11/11361A1984.geojson"
S3="https://dataforgood-fb-data.s3.us-east-1.amazonaws.com/forests/v2/global/dinov3_global_chm_v2_ml3/chm/"
OVERPASS=["https://overpass-api.de/api/interpreter","https://overpass.kumi.systems/api/interpreter","https://overpass.private.coffee/api/interpreter"]
HEADERS={"User-Agent":"YokozeShadeMap/1.0 (academic open-data mapping; https://github.com/usakooon/YokozeShadeMap)"}
DATE="2026-06-21"; HOURS=[9,12,15]
ALLOWED=set("trunk trunk_link primary primary_link secondary secondary_link tertiary tertiary_link unclassified residential living_street service pedestrian footway path track steps cycleway road".split())
def log(s): print(s,flush=True)
def write_json(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,separators=(",",":"),allow_nan=False),encoding="utf-8")
def feature(g,p): return {"type":"Feature","geometry":mapping(g),"properties":p}
def fc(f): return {"type":"FeatureCollection","features":f}
def transformer(a,b): return Transformer.from_crs(a,b,always_xy=True)
def tf(g,a,b): return shp_transform(transformer(a,b).transform,g)
def request_json(url,params=None):
    res=requests.get(url,params=params,headers=HEADERS,timeout=(20,150))
    res.raise_for_status()
    return res.json()
def get_boundary():
    p=RAW/"boundary.geojson"
    if not p.exists(): write_json(p,request_json(BOUNDARY))
    obj=json.loads(p.read_text())
    gs=[shape(f["geometry"]) for f in obj["features"]] if obj["type"]=="FeatureCollection" else [shape(obj["geometry"] if obj["type"]=="Feature" else obj)]
    g=make_valid(unary_union(gs))
    if g.is_empty or not (138.9 < g.centroid.x < 139.3 and 35.8 < g.centroid.y < 36.2):
        raise ValueError("Boundary not Yokose")
    return g
def tile_xy(lon,lat,z=10):
    n=2**z
    return (int((lon+180)/360*n),int((1-math.asinh(math.tan(math.radians(lat)))/math.pi)/2*n))
def quadkey(x,y,z=10):
    return "".join(str(((x>>i)&1)+2*((y>>i)&1)) for i in range(z-1,-1,-1))
def keys(bounds):
    w,s,e,n=bounds; x0,y0=tile_xy(w,n); x1,y1=tile_xy(e,s)
    return [quadkey(x,y) for x in range(x0,x1+1) for y in range(y0,y1+1)]
def write_cog(path,arr,trans,crs,nodata=None,dtype=None):
    from rasterio.io import MemoryFile
    with MemoryFile() as mem:
        with mem.open(driver="GTiff",width=arr.shape[1],height=arr.shape[0],count=1,
                      dtype=dtype or arr.dtype,crs=crs,transform=trans,nodata=nodata) as d:
            d.write(arr,1)
        with mem.open() as d:
            rio_copy(d,str(path),driver="COG",compress="DEFLATE",blocksize=512,overview_resampling="NEAREST")
    if path.stat().st_size>=95*1024**2:
        raise RuntimeError(f"{path} exceeds safe git file limit")
def canopy(bound, transform, dims):
    area_ll=tf(bound,CRS,LL)
    wanted=keys(area_ll.bounds); log(f"CHM tiles: {wanted}")
    arr=np.full(dims,NODATA,dtype=np.float32); metadata=[]
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",GDAL_HTTP_TIMEOUT="75",GDAL_HTTP_MAX_RETRY="2",GDAL_HTTP_RETRY_DELAY="2"):
        for key in wanted:
            url=S3+key+".tif"
            log(f"Opening {url}")
            with rasterio.open(url) as src:
                if src.crs is None or src.count<1: raise RuntimeError(f"Bad source: {key}")
                b=transform_bounds(CRS,src.crs,*bound.bounds,densify_pts=21)
                wf=from_bounds(*b,transform=src.transform)
                c0=max(0,math.floor(wf.col_off)-2); r0=max(0,math.floor(wf.row_off)-2)
                c1=min(src.width,math.ceil(wf.col_off+wf.width)+2); r1=min(src.height,math.ceil(wf.row_off+wf.height)+2)
                if c1<=c0 or r1<=r0: continue
                scale=src.scales[0] if src.scales else 1
                offset=src.offsets[0] if src.offsets else 0
                info={"quadkey":key,"url":url,"crs":str(src.crs),"resolution":list(src.res),"dtype":src.dtypes[0],"nodata":src.nodata,"scale":scale,"offset":offset,"windows":[]}
                if src.nodata is not None and not math.isfinite(src.nodata): info["nodata"]=str(src.nodata)
                # Save untouched original values in small source-grid COG windows, not the full global tiles.
                for row in range(r0,r1,2048):
                    for col in range(c0,c1,2048):
                        w=Window(col,row,min(2048,c1-col),min(2048,r1-row))
                        tr=src.window_transform(w); p=RAW/"chm"/f"{key}_{row}_{col}.tif"
                        if p.exists():
                            with rasterio.open(p) as saved: data=saved.read(1)
                        else:
                            data=src.read(1,window=w)
                            write_cog(p,data,tr,src.crs,src.nodata)
                        info["windows"].append({"file":str(p),"row_off":row,"col_off":col,"width":int(w.width),"height":int(w.height)})
                        a=data.astype(np.float32)*scale+offset
                        invalid=~np.isfinite(a)|(a<0)|(a>96)
                        # Zero is intentionally a conservative "no detected canopy", even if source nodata is zero.
                        # CHMv2 zeros may include missing imagery; no separate observation-date mask is used.
                        if src.nodata is not None and src.nodata != 0: invalid|=(data==src.nodata)
                        a[invalid]=NODATA
                        reproject(a,arr,src_transform=tr,src_crs=src.crs,src_nodata=NODATA,
                                  dst_transform=transform,dst_crs=CRS,dst_nodata=NODATA,
                                  resampling=Resampling.nearest,init_dest_nodata=False,num_threads=2)
                metadata.append(info)
    if not np.any(arr>=THRESHOLD): raise RuntimeError("No positive vegetation values: data unavailable")
    return arr,metadata
def get_osm(boundary):
    p=RAW/"osm_overpass.json"
    if p.exists(): obj=json.loads(p.read_text()); return obj,"cached; original response preserved"
    w,s,e,n=boundary.bounds
    bb=f"{s:.7f},{w:.7f},{n:.7f},{e:.7f}"
    query=f'[out:json][timeout:100];(way["highway"]({bb});way["waterway"~"^(river|stream)$"]({bb}););out geom;'
    for ep in OVERPASS:
        try:
            log(f"OSM request: {ep}")
            obj=request_json(ep,{"data":query})
            if obj.get("remark") or not obj.get("elements"): raise RuntimeError(obj.get("remark","No OSM features"))
            write_json(p,obj); (RAW/"overpass_query.txt").write_text(query); return obj,ep
        except Exception as e: log(f"Overpass error: {e}"); time.sleep(3)
    raise RuntimeError("All Overpass endpoints failed")
def lines(g):
    if g.is_empty: return
    if g.geom_type=="LineString": yield g
    elif hasattr(g,"geoms"):
        for a in g.geoms: yield from lines(a)
def road_segments(osm,bound):
    roads=[]; rivers=[]
    for el in osm["elements"]:
        t=el.get("tags",{}); coords=[(p["lon"],p["lat"]) for p in el.get("geometry",[]) if p and "lon" in p]
        if len(coords)<2: continue
        g=tf(LineString(coords),LL,CRS).intersection(bound)
        for part in lines(g):
            if part.length<0.01: continue
            if t.get("waterway") in ("river","stream"):
                rivers.append(feature(tf(part,CRS,LL),{"name":t.get("name",""),"waterway":t["waterway"],"osm_id":el["id"]}))
            if t.get("highway") not in ALLOWED or t.get("foot") in ("no","private") or t.get("access") in ("no","private") or t.get("tunnel") not in (None,"no"): continue
            if t.get("area")=="yes": continue
            for start in np.arange(0,part.length,SEG):
                l=substring(part,float(start),min(float(start+SEG),part.length))
                if l.geom_type=="LineString" and l.length>=2:
                    roads.append((l,{"osm_id":el["id"],"name":t.get("name",""),"highway":t["highway"],"length_m":round(l.length,2)}))
    if not roads: raise RuntimeError("No eligible mapped roads")
    return roads,rivers
def shifted_or(dst,src,dr,dc):
    ny,nx=dst.shape
    if abs(dr)>=ny or abs(dc)>=nx:return
    dy=slice(max(0,dr),min(ny,ny+dr)); sy=slice(max(0,-dr),min(ny,ny-dr))
    dx=slice(max(0,dc),min(nx,nx+dc)); sx=slice(max(0,-dc),min(nx,nx-dc))
    dst[dy,dx]|=src[sy,sx]
def make_shadow(arr,alt,az):
    """Opaque column projection onto a flat horizontal plane, no terrain or buildings."""
    result=arr>=THRESHOLD
    if alt<=0: raise ValueError("Sun below horizon")
    tan=math.tan(math.radians(alt)); azi=math.radians(az)
    limit=int(math.ceil(float(arr.max())/tan/RES))
    offsets={}
    for i in range(1,limit+1):
        dist=i*RES
        dr=round(dist*math.cos(azi)/RES); dc=round(-dist*math.sin(azi)/RES)
        if not(dr or dc): continue
        offsets[(dr,dc)]=math.hypot(dr,dc)*RES
    for (dr,dc),dist in offsets.items():
        shifted_or(result,arr>=max(THRESHOLD,dist*tan),dr,dc)
    return result
def solar(bound_ll):
    c=bound_ll.centroid
    ts=pd.DatetimeIndex([f"{DATE} {h:02}:00:00" for h in HOURS],tz="Asia/Tokyo")
    sp=pvlib.solarposition.get_solarposition(ts,c.y,c.x)
    # Convert true north azimuth to projected grid north.
    convergence=Proj(CRS).get_factors(c.x,c.y).meridian_convergence
    return [{"time":f"{h:02}:00","altitude":round(float(row.elevation),3),"azimuth":round(float(row.azimuth),3),
             "grid_azimuth":float(row.azimuth)-convergence} for h,(_,row) in zip(HOURS,sp.iterrows())]
def local_mask(g,trans,dims):
    ws=from_bounds(*g.bounds,transform=trans)
    r0=max(0,math.floor(ws.row_off)); c0=max(0,math.floor(ws.col_off))
    r1=min(dims[0],math.ceil(ws.row_off+ws.height)); c1=min(dims[1],math.ceil(ws.col_off+ws.width))
    if r0>=r1 or c0>=c1: return None
    w=Window(c0,r0,c1-c0,r1-r0)
    mask=geometry_mask([mapping(g)],out_shape=(r1-r0,c1-c0),transform=window_transform(w,trans),invert=True)
    return (slice(r0,r1),slice(c0,c1)),mask
def stats(arr,mask,shadows):
    total=np.count_nonzero(mask); valid=mask&(arr>=0); n=np.count_nonzero(valid)
    result={"samples":int(n),"data_coverage_pct":round(float(n/total*100),2) if total else 0}
    if not n or n/total<0.8:
        return {**result,"canopy_pct":None,"shade_09":None,"shade_12":None,"shade_15":None}
    result["canopy_pct"]=round(float(np.count_nonzero(valid&(arr>=THRESHOLD))/n*100),2)
    for h,sh in zip(HOURS,shadows): result[f"shade_{h:02}"]=round(float(np.count_nonzero(valid&sh)/n*100),2)
    return result
def preview(arr, trans, geom):
    # Output ≤3000px on each side. This is a visual preview, not the analysis raster.
    ll=tf(geom,CRS,LL); b=transform_bounds(CRS,WM,*geom.bounds,densify_pts=21)
    cell=max(4.0,(b[2]-b[0])/2800,(b[3]-b[1])/2800)
    width=math.ceil((b[2]-b[0])/cell); height=math.ceil((b[3]-b[1])/cell)
    tt=from_origin(b[0],b[3],cell,cell)
    a=np.full((height,width),NODATA,np.float32)
    reproject(arr,a,src_transform=trans,src_crs=CRS,src_nodata=NODATA,dst_transform=tt,dst_crs=WM,dst_nodata=NODATA,resampling=Resampling.nearest)
    rgba=np.zeros((height,width,4),np.uint8)
    levels=[2,5,10,20,30]; colors=[(178,220,141),(110,175,105),(49,132,84),(25,100,69),(11,70,54)]
    for level,col in zip(levels,colors):
        m=a>=level;rgba[m,:3]=col;rgba[m,3]=180
    Image.fromarray(rgba).save(WEB/"canopy.png",optimize=True)
    conv=transformer(WM,LL); left,top=conv.transform(tt.c,tt.f); right,bottom=conv.transform(tt.c+width*cell,tt.f-height*cell)
    return [[left,top],[right,top],[right,bottom],[left,bottom]]
def main():
    bound_ll=get_boundary(); bound=tf(bound_ll,LL,CRS); area=bound.buffer(HALO)
    left,bottom,right,top=area.bounds
    left=math.floor(left/RES)*RES; top=math.ceil(top/RES)*RES
    dims=(math.ceil((top-bottom)/RES),math.ceil((right-left)/RES))
    tr=from_origin(left,top,RES,RES)
    log(f"Analysis grid: {dims}, {RES} m")
    arr,sources=canopy(area,tr,dims)
    townmask=geometry_mask([mapping(bound)],out_shape=dims,transform=tr,invert=True)
    observed=townmask&(arr>=0)
    observed_pct=float(observed.sum()/townmask.sum()*100)
    if observed_pct<80: raise RuntimeError(f"Only {observed_pct:.1f}% raster footprint coverage")
    solar_info=solar(bound_ll); shadow=[]
    for sun in solar_info:
        log(f"Shadow {sun}")
        shadow.append(make_shadow(arr,sun["altitude"],sun["grid_azimuth"]))
    osm,endpoint=get_osm(bound_ll); roads,rivers=road_segments(osm,bound)
    road_features=[]; buffers=[]; total_length=0
    for line,props in roads:
        g=line.buffer(BUFFER,cap_style=2).intersection(bound)
        if g.is_empty: continue
        local=local_mask(g,tr,dims)
        if local is None: continue
        sl,mask=local
        p={**props,**stats(arr[sl],mask,[x[sl] for x in shadow])}
        road_features.append(feature(tf(line,CRS,LL),p)); buffers.append(g); total_length+=line.length
    if not buffers: raise RuntimeError("No road buffers")
    unionmask=rasterize([(g,1) for g in buffers],out_shape=dims,transform=tr,fill=0,dtype="uint8").astype(bool)
    overall=stats(arr,unionmask,shadow)
    town=stats(arr,townmask,shadow)
    if overall["canopy_pct"] is None: raise RuntimeError("Insufficient eligible road raster samples")
    # The analysis and raw windows retain numeric values; web uses vector statistics and image preview.
    # Clip CHM to municipal boundary only after shadow casting from buffered surroundings.
    clipped=np.where(townmask,arr,NODATA)
    write_cog(OUT/"canopy_height_2m.tif",clipped.astype(np.float32),tr,CRS,NODATA)
    for h,sh in zip(HOURS,shadow):
        shdata=np.where(observed,sh.astype(np.uint8),255).astype(np.uint8)
        write_cog(OUT/f"tree_shadow_{h:02}_2m.tif",shdata,tr,CRS,255)
    coords=preview(clipped,tr,bound)
    write_json(WEB/"boundary.geojson",fc([feature(bound_ll,{"name":"横瀬町"})]))
    write_json(WEB/"rivers.geojson",fc(rivers))
    write_json(WEB/"roads.geojson",fc(road_features))
    # All summaries derive from the actual data above. Never generate synthetic results.
    summary={"status":"complete","created_utc":datetime.now(timezone.utc).isoformat(),"bounds":list(bound_ll.bounds),
             "image_coordinates":coords,"resolution_m":RES,"threshold_m":THRESHOLD,"buffer_each_side_m":BUFFER,
             "segment_target_m":SEG,"date":DATE,"solar":solar_info,"road_segments":len(road_features),
             "road_length_km":round(total_length/1000,2),"road_buffer_sample_area_m2":overall["samples"]*RES**2,
             "raster_footprint_coverage_pct":round(observed_pct,2),"overall":overall,"town":town,
             "osm_base_date":osm.get("osm3s",{}).get("timestamp_osm_base"),
             "method":"Native-grid CHMv2 data windows; nearest-neighbor to EPSG:6677 / 2 m. Potential opaque-column shade on flat horizontal plane; no terrain/buildings; zero may include missing imagery."}
    write_json(WEB/"summary.json",summary)
    write_json(RAW/"sources.json",{"boundary":BOUNDARY,"chm":sources,"osm_endpoint":endpoint,"retrieved_utc":summary["created_utc"],
         "chm_license":"CC BY 4.0","osm_license":"ODbL 1.0","notes":"CHM native-grid rectangular subsets preserve original samples; no full worldwide tiles copied. Zero ambiguous. Raw OSM includes area bbox, derived data exact administrative boundary."})
    log(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=="__main__": main()

