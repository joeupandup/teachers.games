for (const [x,y,z,w,h,d,kind] of archiveShell()) {
    const left=x-w/2, right=x+w/2, bottom=y-h/2, top=y+h/2, back=z-d/2, front=z+d/2;
    const wall="#83a1b8";
    if (kind==="ceiling") {
        // Stop at the archive's inner doorway. The passage has its own lower roof.
        b.box([x,y,z-P.neck/2],[w,h,d-P.neck],B[1]);
    } else if (kind==="roof") {
        b.face([[left,bottom,back],[right,bottom,back],[right,bottom,front],[left,bottom,front]],B[1]);
    } else if (kind==="jamb") {
        const edge=x<0?right:left;
        // Trim the wall to the inside edges of the 28 cm door posts.
        const near=front-(.14-.096), far=back+(.14-.095);
        const side=[[edge,bottom,near],[edge,bottom,far],[edge,top,far],[edge,top,near]];
        b.face(x<0?side:side.reverse(),wall);
    } else if (kind==="return") {
        // The jambs and roof already supply the narrow faces at the other end.
        b.face([[left,bottom,back],[left,top,back],[right,top,back],[right,bottom,back]],wall);
    } else {
        b.box([x,y,z],[w,h,d],kind==="side"?"#9ac1ca":wall);
    }
}

