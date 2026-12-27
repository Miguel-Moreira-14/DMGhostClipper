using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

// Locate condensed white notification text by stroke geometry, without a screen anchor.
// Coordinates in the search are relative to the height of the capital I.
public class HudScan {
    byte[] pixels;
    int width, height, stride;
    int px, py, size;
    public int X, Y, Scale, CyanX, CyanY;
    public double Score;
    public bool Tracked;
    public string Strip;
    int G(int x,int y) { return pixels[y*stride+x*3+1]; }
    int Bar(int x,int y,int r) {
        return 2*G(x,y)-G(x-r,y)-G(x+r,y);
    }
    // Require a bright stem with serifs, two neighbouring A peaks and a crossed X.
    // Contrast correlation removes local brightness and favours the whole word.
    static readonly int[][] Word = {
        new[]{30,17,17,17,30,17,17,17,30},
        new[]{4,4,10,10,10,10,31,17,17},
        new[]{31,4,4,4,4,4,4,4,31},
        new[]{17,17,10,10,4,10,10,17,17},
        new[]{4,4,10,10,10,10,31,17,17}
    };
    double Letter(int x,int y,int s,int[] mask) {
        double sum=0, sq=0, ink=0;
        int n=0;
        for(int j=-4;j<=4;j++)
          for(int i=-2;i<=2;i++) {
            int value=G(x+(int)Math.Round(i*.105*s), y+(int)Math.Round(j*.115*s));
            sum+=value; sq+=value*value;
            if((mask[j+4] & (1<<(i+2)))!=0) { ink+=value; n++; }
          }
        return (ink-sum*n/45)/Math.Sqrt((sq-sum*sum/45+5000)*n*(1-n/45.0));
    }
    double WordScore(int x,int y,int s) {
        double total=0;
        for(int i=0;i<5;i++) {
            int mid=x+(int)Math.Round((i-2)*.77*s);
            double best=Letter(mid,y,s,Word[i]);
            if(i!=2) best=Math.Max(best,Math.Max(Letter(mid-1,y,s,Word[i]),Letter(mid+1,y,s,Word[i])));
            if(best<.12) return 0;
            total+=best;
        }
        return total/5;
    }
    void Search(int left,int right,int top,int bottom,int low,int high) {
        for(int y=top;y<bottom;y+=2) {
            for(int x=left;x<right;x++) {
                int p=y*stride+3*x;
                if(pixels[p+1]<142 || pixels[p+2]<135 || pixels[p]<100) continue;
                if(G(x-1,y)>G(x,y) || G(x+1,y)>=G(x,y) || Bar(x,y,3)<85) continue;
                for(int s=low;s<=high;s++) {
                    if(x<6*s || x+3*s>=width || y<s || y+s>=height) continue;
                    int r=Math.Max(2,s/5), q=s/4;
                    if(Bar(x,y-q,r)<65 || Bar(x,y+q,r)<65) continue;
                    int ax=x-(int)Math.Round(.77*s);
                    int cross=2*x-ax, last=x+(int)Math.Round(1.54*s);
                    for(int j=y-2;j<=y+2;j++) {
                        if(j<s || j+s>=height) continue;
                        int t=j-s/2+1, u=j+s/2-1;
                        int serif=G(x-r+1,t)+G(x+r-1,t)+G(x-r+1,u)+G(x+r-1,u)
                              -G(x-r,j)-G(x+r,j)-G(x-r,j-q)-G(x+r,j+q);
                        if(serif<80) continue;
                        int a=Peak(ax,t+1,r), c=Peak(last,t+1,r);
                        int k=Peak(cross,j,r);
                        if(Math.Min(a,c)<5 || k<20) continue;
                        double score=WordScore(x,j,s);
                        if(score>Score) { Score=score; X=x; Y=j; Scale=s; }
                    }
                }
            }
        }
    }
    int Peak(int x,int y,int r) {
        return Math.Max(Bar(x,y,r),Math.Max(Bar(x+1,y,r),Bar(x-1,y,r)));
    }
    public void Find(Bitmap img) {
        width=img.Width; height=img.Height;
        var fmt=PixelFormat.Format24bppRgb;
        var bits=img.LockBits(new Rectangle(0,0,width,height),ImageLockMode.ReadOnly,fmt);
        try {
            stride=bits.Stride;
            if(pixels==null || pixels.Length!=stride*height) pixels=new byte[stride*height];
            Marshal.Copy(bits.Scan0,pixels,0,pixels.Length);
        } finally { img.UnlockBits(bits); }
        X=Y=Scale=0; Score=.48; Strip=null;
        int low=Math.Max(8,Math.Min(width,height)/140/2*2);
        int high=Math.Min(48,Math.Max(28,Math.Min(width,height)/28));
        if(size>0)
            Search(Math.Max(4,px-size),Math.Min(width-4,px+size),Math.Max(0,py-size),
                   Math.Min(height,py+size),Math.Max(low,size-2),Math.Min(high,size+2));
        Tracked=Scale>0;
        if(!Tracked) Search(4,width-4,0,height,low,high);
        px=X; py=Y; size=Scale;
        CyanX=CyanY=-1;
        if(size==0) return;
        // A cyan cluster is only a possible secondary region, never a kill vote.
        int max=0;
        for(int y=0;y<height-size;y+=size/2)
          for(int x=0;x<width-size;x+=size/2) {
            int hits=0;
            for(int j=y;j<y+size;j+=2)
              for(int i=x;i<x+size;i+=2) {
                int z=j*stride+i*3;
                if(pixels[z]>156 && pixels[z+1]>120 && pixels[z]-pixels[z+2]>55 &&
                   pixels[z+1]-pixels[z+2]>32) hits++;
              }
            // Reject solid overlays and bars continuing outside the proposed box.
            if(hits<=max || hits<=size || hits>=size*size/6) continue;
            int adjacent=0;
            for(int j=y;j<y+size;j+=2)
              for(int i=x-size/2;i<=x+size+size/2;i+=size*2) {
                if(i<0 || i>=width) continue;
                int z=j*stride+i*3;
                if(pixels[z]>156 && pixels[z+1]>120 && pixels[z]-pixels[z+2]>55) adjacent++;
              }
            if(adjacent<size/4) {max=hits; CyanX=x; CyanY=y;}
          }
        byte[] line=new byte[9*size*2*size];
        for(int j=0;j<size*2;j++)
            for(int i=0;i<9*size;i++)
                line[j*9*size+i]=(byte)G(X-6*size+i,Y-size+j);
        Strip=Convert.ToBase64String(line);
    }
}
