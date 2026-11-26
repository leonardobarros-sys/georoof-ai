import { useEffect } from 'react'
import { MapContainer, TileLayer, GeoJSON, useMap } from 'react-leaflet'
import L from 'leaflet'
import { MapPinned } from 'lucide-react'
import type { ImageAsset } from '../types'

function FitBounds({ image }: { image: ImageAsset | null }) {
  const map = useMap()
  useEffect(() => {
    if (!image?.footprint_geojson) return
    const layer = L.geoJSON(image.footprint_geojson)
    const bounds = layer.getBounds()
    if (bounds.isValid()) {
      map.fitBounds(bounds.pad(0.2))
    }
  }, [image, map])
  return null
}

type MapViewProps = {
  selectedImage: ImageAsset | null
}

export function MapView({ selectedImage }: MapViewProps) {
  return (
    <div className="panel map-panel">
      <div className="panel-heading">
        <div>
          <h2>Visualização geográfica</h2>
          <p>Extensão espacial da imagem selecionada</p>
        </div>
        <span className="tag">EPSG:4326</span>
      </div>
      <div className="map-wrap">
        <MapContainer center={[-3.9, -45.7]} zoom={12} scrollWheelZoom className="map">
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          {selectedImage?.footprint_geojson && (
            <GeoJSON
              key={selectedImage.id}
              data={selectedImage.footprint_geojson}
              style={{
                color: '#16a36a',
                weight: 2,
                fillColor: '#22c783',
                fillOpacity: 0.18,
              }}
            />
          )}
          <FitBounds image={selectedImage} />
        </MapContainer>
        {!selectedImage && (
          <div className="map-empty">
            <MapPinned size={30} />
            <strong>Nenhuma imagem selecionada</strong>
            <span>Importe um GeoTIFF para visualizar sua extensão.</span>
          </div>
        )}
      </div>
    </div>
  )
}
