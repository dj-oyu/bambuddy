var e=[0,1,2,0,2,3,0,3,4,0,4,5,0,5,6,0,6,1,5,4,7,5,7,6],t={0:[.42,.45,.5],1:[.85,.51,.17],2:[.21,.45,.76],3:[.35,.75,.85],4:[.16,.68,.4],5:[.66,.42,.85],6:[.55,.45,.35],7:[.95,.85,.25],8:[.9,.35,.65],9:[.9,.25,.25],10:[.6,.82,.55],11:[.3,.72,.7]};function n(e){let t=Math.round(e[0]*255),n=Math.round(e[1]*255),r=Math.round(e[2]*255);return t<<16|n<<8|r}function r(e,r){let i=e.length,a=r>0?r:.42,o=Array(i);for(let t=0;t<i;t++){let n=e[t].z;o[t]=Math.max(.02,t===0?n:n-e[t-1].z)}let s=[],c=[],l=[],u=[],d=[],f=[],p=[],m=[],h=[],g=[],_=new Float64Array(16),v=[],y=[],b=-1,x=0,S=0,C=0,w=-1,T=0,E=1e-4,D=(e,t,n,r,i,a)=>(s.push(e),c.push(t),l.push(n),f.push(r),u.push(i),d.push(a),p.push(T),m.push(!1),s.length-1);for(let t=0;t<i;t++){let n=e[t].paths,r=e[t].widths,i=o[t];if(T=t,n)for(let e=0;e<n.length;e+=8){let o=n[e+3],s=n[e],c=n[e+1],l=n[e+2],u=n[e+4],d=n[e+5],f=n[e+6];if(o===0){v.push(s,c,l,u,d,f),y.push(t);continue}let p=r&&r[e/8]>0?r[e/8]:a;o<16&&(_[o]+=Math.hypot(u-s,d-c));let T;b>=0&&w===o&&Math.abs(x-s)<E&&Math.abs(S-c)<E&&Math.abs(C-l)<E?(T=b,D(u,d,f,o,i,p)):(T=D(s,c,l,o,i,p),D(u,d,f,o,i,p)),m[T]=!0,b=T+1,x=u,S=d,C=f,w=o,h.push(T),g.push(t)}}let O=s.length,k=h.length,A=new Float32Array(O*4),j=new Float32Array(O*4),M=0,N=!1,P=1/0,F=1/0,I=1/0,L=-1/0,R=-1/0,z=-1/0;for(let e=0;e<O;e++){let r=u[e],i=s[e],a=c[e],o=l[e]-.5*r;A[e*4]=i,A[e*4+1]=a,A[e*4+2]=o;let p=e>0&&m[e-1],h=m[e],g=0;if(p||h){let t=p?s[e]-s[e-1]:0,n=p?c[e]-c[e-1]:0,r=p?l[e]-l[e-1]:0,i=h?s[e+1]-s[e]:0,a=h?c[e+1]-c[e]:0,o=h?l[e+1]-l[e]:0;g=Math.atan2(t*a-n*i,t*i+n*a+r*o)}j[e*4]=r,j[e*4+1]=d[e],j[e*4+2]=g,j[e*4+3]=n(t[f[e]]||t[1]),(!Number.isFinite(i)||!Number.isFinite(a)||!Number.isFinite(o)||!Number.isFinite(g))&&(N=!0),M=Math.max(M,Math.abs(i),Math.abs(a),Math.abs(o)),i<P&&(P=i),i>L&&(L=i),a<F&&(F=a),a>R&&(R=a),o<I&&(I=o),o>z&&(z=o)}let B=new Uint32Array(k*4);for(let e=0;e<k;e++)B[e*4]=h[e],B[e*4+1]=g[e];let V={vType:new Uint8Array(O),vWidth:new Float32Array(O),vHeight:new Float32Array(O),vLayer:new Int32Array(O)};for(let e=0;e<O;e++)V.vType[e]=f[e],V.vWidth[e]=d[e],V.vHeight[e]=u[e],V.vLayer[e]=p[e];let H=new Int32Array(i+1);{let e=0;for(let t=0;t<i;t++){for(;e<k&&g[e]===t;)e++;H[t+1]=e}}let U=y.length,W=new Float32Array(U*6);for(let e=0;e<W.length;e++)W[e]=v[e];for(let e=0;e<W.length;e+=3){let t=W[e],n=W[e+1],r=W[e+2];t<P&&(P=t),t>L&&(L=t),n<F&&(F=n),n>R&&(R=n),r<I&&(I=r),r>z&&(z=r)}let G=new Int32Array(i+1);{let e=0;for(let t=0;t<i;t++){for(;e<U&&y[e]===t;)e++;G[t+1]=e}}let K=O+U>0?{min:[P,F,I],max:[L,R,z]}:null;return{position:A,hwa:j,segIndex:B,nV:O,nSeg:k,layerSegPrefix:H,travelPos:W,travelPrefix:G,nTrav:U,layerCount:i,maxAbs:M,hasNaN:N,meta:V,typeLengths:_,bbox:K}}var i=[[11,44,122],[19,89,133],[28,136,145],[4,214,15],[170,242,0],[252,249,3],[245,206,10],[227,136,32],[209,104,48],[194,82,60],[148,38,22]].map(e=>[e[0]/255,e[1]/255,e[2]/255]);function a(e,t,n,r){let i=r.length;if(!(n>t))return r[0];let a=(n-t)/(i-1),o=(e-t)/a,s=Math.max(0,Math.min(i-1,Math.floor(o))),c=Math.max(0,Math.min(i-1,s+1)),l=o-s,u=r[s],d=r[c];return[u[0]+(d[0]-u[0])*l,u[1]+(d[1]-u[1])*l,u[2]+(d[2]-u[2])*l]}var o=[{key:`feature`,label:`Feature type`,cont:!1,unit:``},{key:`speed`,label:`Speed`,cont:!0,unit:`mm/s`},{key:`height`,label:`Layer Height`,cont:!0,unit:`mm`},{key:`width`,label:`Line Width`,cont:!0,unit:`mm`},{key:`fan`,label:`Fan Speed`,cont:!0,unit:`%`},{key:`temp`,label:`Temperature`,cont:!0,unit:`°C`}];function s(e,t,n,r){let i=t.vType[n],a=t.vLayer[n],o=a===0;switch(e){case`height`:return t.vHeight[n];case`width`:return t.vWidth[n];case`speed`:return o?r.firstLayerSpeed:r.speedByType[i]??r.speedByType[1];case`fan`:return a<r.closeFanLayers?0:i===9?100:r.fanNormal;case`temp`:return o?r.tempFirst:r.tempNormal;default:return 0}}function c(e,r,c){let{meta:l,nV:u}=e,d=new Float32Array(u*4),f=o.find(e=>e.key===r)||o[0];if(!f.cont){for(let e=0;e<u;e++)d[e*4]=n(t[l.vType[e]]||t[1]);return{color:d,min:0,max:0,viewType:r,label:f.label,unit:f.unit,cont:!1}}let p=1/0,m=-1/0,h=new Float32Array(u);for(let e=0;e<u;e++){let t=s(r,l,e,c);h[e]=t,t<p&&(p=t),t>m&&(m=t)}Number.isFinite(p)||(p=0,m=1);for(let e=0;e<u;e++){let t=a(h[e],p,m,i);d[e*4]=n(t)}return{color:d,min:p,max:m,viewType:r,label:f.label,unit:f.unit,cont:!0}}var l=`
precision highp float;
precision highp int;
precision highp sampler2D;
precision highp usampler2D;
#define POINTY_CAPS
#define FIX_TWISTING
const vec3  light_top_dir = vec3(-0.4574957, 0.4574957, 0.7624929);
const float light_top_diffuse = 0.6 * 0.8;
const float light_top_specular = 0.6 * 0.125;
const float light_top_shininess = 20.0;
const vec3  light_front_dir = vec3(0.6985074, 0.1397015, 0.6985074);
const float light_front_diffuse = 0.6 * 0.3;
const float ambient = 0.3;
const float emission = 0.15;
const vec3 UP = vec3(0, 0, 1);
uniform mat4 view_matrix;
uniform mat4 projection_matrix;
uniform vec3 camera_position;
uniform sampler2D position_tex;
uniform sampler2D height_width_angle_tex;
uniform int layer_lo;   // 25단계: 이중 슬라이더 하한(레이어). 범위 밖 세그먼트는 셰이더가 O(1) 클립.
uniform int layer_hi;   //          상한은 instanceCount 로 컷(레이어 순 정렬).
in float vertex_id_float;
in uint seg_id_a_u;     // 인스턴스 어트리뷰트(구 segment_index_tex.r) — 어트리뷰트 fetch 가 texelFetch 보다 쌈
in uint seg_layer_u;    // 인스턴스 어트리뷰트(구 segment_index_tex.g)
out vec3 color;
vec3 decode_color(float col) {
  int c = int(round(col));
  int r = (c >> 16) & 0xFF;
  int g = (c >> 8) & 0xFF;
  int b = (c >> 0) & 0xFF;
  float f = 1.0 / 255.0;
  return f * vec3(r, g, b);
}
float lighting(vec3 eye_position, vec3 eye_normal) {
  float top_diffuse = light_top_diffuse * max(dot(eye_normal, light_top_dir), 0.0);
  float front_diffuse = light_front_diffuse * max(dot(eye_normal, light_front_dir), 0.0);
  float top_specular = light_top_specular * pow(max(dot(-normalize(eye_position), reflect(-light_top_dir, eye_normal)), 0.0), light_top_shininess);
  return ambient + top_diffuse + front_diffuse + top_specular + emission;
}
ivec2 tex_coord(sampler2D sampler, int id) {
  ivec2 tex_size = textureSize(sampler, 0);
  return (tex_size.y == 1) ? ivec2(id, 0) : ivec2(id % tex_size.x, id / tex_size.x);
}
void main() {
  int vertex_id = int(vertex_id_float);
  int seg_layer = int(seg_layer_u);
  if (seg_layer < layer_lo || seg_layer > layer_hi) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }   // 범위 밖 → 클립
  int id_a = int(seg_id_a_u);
  int id_b = id_a + 1;
  vec3 pos_a = texelFetch(position_tex, tex_coord(position_tex, id_a), 0).xyz;
  vec3 pos_b = texelFetch(position_tex, tex_coord(position_tex, id_b), 0).xyz;
  vec3 line = pos_b - pos_a;
  float line_len = length(line);
  vec3 line_dir;
  if (line_len < 1e-4)
    line_dir = vec3(1.0, 0.0, 0.0);
  else
    line_dir = line / line_len;
  vec3 line_right_dir;
  if (abs(dot(line_dir, UP)) > 0.9) {
    line_right_dir = normalize(cross(vec3(1, 0, 0), line_dir));
  }
  else
    line_right_dir = normalize(cross(line_dir, UP));
  vec3 line_up_dir = normalize(cross(line_right_dir, line_dir));
  const vec2 horizontal_vertical_view_signs_array[16] = vec2[](
    vec2(1.0, 0.0), vec2(0.0, 1.0), vec2(0.0, 0.0), vec2(0.0, -1.0),
    vec2(0.0, -1.0), vec2(1.0, 0.0), vec2(0.0, 1.0), vec2(0.0, 0.0),
    vec2(0.0, 1.0), vec2(-1.0, 0.0), vec2(0.0, 0.0), vec2(1.0, 0.0),
    vec2(1.0, 0.0), vec2(0.0, 1.0), vec2(-1.0, 0.0), vec2(0.0, 0.0)
    );
  int id = vertex_id < 4 ? id_a : id_b;
  vec3 endpoint_pos = vertex_id < 4 ? pos_a : pos_b;
  vec4 hwa_color = texelFetch(height_width_angle_tex, tex_coord(height_width_angle_tex, id), 0);   // .xyz=h/w/angle, .w=packed color
  vec3 height_width_angle = hwa_color.xyz;
#ifdef FIX_TWISTING
  int closer_id = (dot(camera_position - pos_a, camera_position - pos_a) < dot(camera_position - pos_b, camera_position - pos_b)) ? id_a : id_b;
  vec3 closer_pos = (closer_id == id_a) ? pos_a : pos_b;
  vec3 camera_view_dir = normalize(closer_pos - camera_position);
  vec3 closer_height_width_angle = texelFetch(height_width_angle_tex, tex_coord(height_width_angle_tex, closer_id), 0).xyz;
  vec3 diagonal_dir_border = normalize(closer_height_width_angle.x * line_up_dir + closer_height_width_angle.y * line_right_dir);
#else
  vec3 camera_view_dir = normalize(endpoint_pos - camera_position);
  vec3 diagonal_dir_border = normalize(height_width_angle.x * line_up_dir + height_width_angle.y * line_right_dir);
#endif
  bool is_vertical_view = abs(dot(camera_view_dir, line_up_dir)) / abs(dot(diagonal_dir_border, line_up_dir)) >
    abs(dot(camera_view_dir, line_right_dir)) / abs(dot(diagonal_dir_border, line_right_dir));
  vec2 signs = horizontal_vertical_view_signs_array[vertex_id + 8 * int(is_vertical_view)];
#ifndef POINTY_CAPS
  if (vertex_id == 2 || vertex_id == 7) signs = -horizontal_vertical_view_signs_array[(vertex_id - 2) + 8 * int(is_vertical_view)];
#endif
  float view_right_sign = sign(dot(-camera_view_dir, line_right_dir));
  float view_top_sign = sign(dot(-camera_view_dir, line_up_dir));
  float half_height = 0.5 * height_width_angle.x;
  float half_width = 0.5 * height_width_angle.y;
  vec3 horizontal_dir = half_width * line_right_dir;
  vec3 vertical_dir = half_height * line_up_dir;
  float horizontal_sign = signs.x * view_right_sign;
  float vertical_sign = signs.y * view_top_sign;
  vec3 pos = endpoint_pos + horizontal_sign * horizontal_dir + vertical_sign * vertical_dir;
  if (vertex_id == 2 || vertex_id == 7) {
    float line_dir_sign = (vertex_id == 2) ? -1.0 : 1.0;
    if (height_width_angle.z == 0.0) {
#ifdef POINTY_CAPS
      pos += line_dir_sign * line_dir * half_width;
#endif
    }
    else {
      pos += line_dir_sign * line_dir * half_width * sin(abs(height_width_angle.z) * 0.5);
      pos += sign(height_width_angle.z) * horizontal_dir * cos(abs(height_width_angle.z) * 0.5);
    }
  }
  vec3 eye_position = (view_matrix * vec4(pos, 1.0)).xyz;
  vec3 eye_normal = (view_matrix * vec4(normalize(pos - endpoint_pos), 0.0)).xyz;
  vec3 color_base = decode_color(hwa_color.w);
  color = color_base * lighting(eye_position, eye_normal);
  gl_Position = projection_matrix * vec4(eye_position, 1.0);
}
`,u=`
precision highp float;
in vec3 color;
out vec4 fragment_color;
void main() {
  fragment_color = vec4(color, 1.0);
}
`;function d(t,n){let r=(e,n)=>{let r=Math.min(2048,Math.max(1,n)),i=Math.max(1,Math.ceil(n/r)),a=new Float32Array(r*i*4);a.set(e.subarray(0,Math.min(e.length,r*i*4)));let o=new t.DataTexture(a,r,i,t.RGBAFormat,t.FloatType);return o.minFilter=o.magFilter=t.NearestFilter,o.generateMipmaps=!1,o.needsUpdate=!0,o},i=r(n.position,n.nV),a=r(n.hwa,n.nV),o=new t.InstancedBufferGeometry;o.setIndex(e),o.setAttribute(`position`,new t.BufferAttribute(new Float32Array(24),3)),o.setAttribute(`vertex_id_float`,new t.BufferAttribute(new Float32Array([0,1,2,3,4,5,6,7]),1));let s=new t.InstancedInterleavedBuffer(n.segIndex,4);o.setAttribute(`seg_id_a_u`,new t.InterleavedBufferAttribute(s,1,0)),o.setAttribute(`seg_layer_u`,new t.InterleavedBufferAttribute(s,1,1)),o.instanceCount=0;let c=new t.RawShaderMaterial({glslVersion:t.GLSL3,uniforms:{view_matrix:{value:new t.Matrix4},projection_matrix:{value:new t.Matrix4},camera_position:{value:new t.Vector3},position_tex:{value:i},height_width_angle_tex:{value:a},layer_lo:{value:0},layer_hi:{value:n.layerCount}},vertexShader:l,fragmentShader:u,side:t.DoubleSide}),d=new t.Mesh(o,c),f=null;if(n.bbox){let{min:e,max:r}=n.bbox,i=new t.Vector3((e[0]+r[0])/2,(e[1]+r[1])/2,(e[2]+r[2])/2),a=Math.hypot(r[0]-e[0],r[1]-e[1],r[2]-e[2])/2+2;f=new t.Sphere(i,a)}d.frustumCulled=!!f,f&&(o.boundingSphere=f);let p=new t.Matrix4,m=new t.Vector3;d.onBeforeRender=(e,t,n)=>{c.uniforms.projection_matrix.value.copy(n.projectionMatrix),c.uniforms.view_matrix.value.multiplyMatrices(n.matrixWorldInverse,d.matrixWorld),p.copy(d.matrixWorld).invert(),n.getWorldPosition(m).applyMatrix4(p),c.uniforms.camera_position.value.copy(m)};let h=new t.BufferGeometry;h.setAttribute(`position`,new t.BufferAttribute(n.travelPos,3)),h.setDrawRange(0,0);let g=new t.LineSegments(h,new t.LineBasicMaterial({color:7041658}));g.frustumCulled=!!f,g.visible=!1,f&&(h.boundingSphere=f);let _=!1,v=0,y=n.layerCount-1,b=()=>{let e=n.travelPrefix[v],t=n.travelPrefix[y+1];h.setDrawRange(_?e*2:0,_?(t-e)*2:0)},x=(e,t)=>{let r=n.layerCount;v=Math.max(0,Math.min(r-1,e|0)),y=Math.max(v,Math.min(r-1,t|0)),c.uniforms.layer_lo.value=v,c.uniforms.layer_hi.value=y,o.instanceCount=n.layerSegPrefix[y+1],b()};return{mesh:d,travLines:g,setVisibleLayers:e=>x(0,(e|0)-1),setLayerRange:x,setTravelVisible:e=>{_=!!e,g.visible=_,b()},setColors:e=>{let t=a.image.data,n=Math.min(e.length,t.length)/4;for(let r=0;r<n;r++)t[r*4+3]=e[r*4];a.needsUpdate=!0},dispose:()=>{o.dispose(),c.dispose(),i.dispose(),a.dispose(),h.dispose(),g.material.dispose()},nSeg:n.nSeg,layerCount:n.layerCount}}export{r as a,d as i,i as n,c as r,t};