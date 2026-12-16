from fastapi import FastAPI, status
from pydantic import BaseModel, Field

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from services.inventory_service.app.database import get_db
from services.inventory_service.app.models import InventoryItem, Reservation
from sqlalchemy.exc import IntegrityError

app = FastAPI(title="Inventory Service")

class InventoryItemResponse(BaseModel):
    product_id: int
    available_quantity: int
    reserved_quantity: int

class InventoryItemRequest(BaseModel):
    product_id: int = Field(ge=0)
    quantity: int = Field(ge=0)

class ReservationRequest(BaseModel):
    product_id: int
    quantity: int = Field(gt = 0)
    order_id: int

class ReservationResponse(BaseModel):
    reservation_id: int
    status: str
    product_id: int
    quantity: int
    order_id: int

@app.get("/health")
def health():
    return {"status": "healthy"}

@app.get("/items/{product_id}", response_model=InventoryItemResponse)
def get_item(product_id: int, db: Session = Depends(get_db)):

    item = db.get(InventoryItem, product_id)

    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Inventory item not found"
        )
    
    return InventoryItemResponse(
        product_id=product_id,
        available_quantity=item.available_quantity,
        reserved_quantity=item.reserved_quantity
    )

@app.post("/reservations", response_model=ReservationResponse, status_code=status.HTTP_201_CREATED)
def create_reservation(reservation: ReservationRequest, db: Session = Depends(get_db)):

    item = (
        db.query(InventoryItem)
        .filter(InventoryItem.id == reservation.product_id)
        .with_for_update()
        .first()
    )

    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Inventory item not found"
        )

    remaining_stock = item.available_quantity - item.reserved_quantity

    if reservation.quantity > remaining_stock:
        raise HTTPException(
            status_code=400,
            detail="Not enough inventory available"
        )

    item.reserved_quantity += reservation.quantity

    new_reservation = Reservation(
        product_id=reservation.product_id,
        quantity=reservation.quantity,
        order_id=reservation.order_id,
        status="RESERVED"
    )
    db.add(new_reservation)
    db.commit()
    db.refresh(new_reservation)

    return ReservationResponse(
        reservation_id=new_reservation.id,
        status=new_reservation.status,
        product_id=new_reservation.product_id,
        quantity=new_reservation.quantity,
        order_id=new_reservation.order_id
    )

@app.post("/reservations/{reservation_id}/commit", status_code=status.HTTP_200_OK)
def commit_reservation(reservation_id: int, db: Session = Depends(get_db)):

    reservation = (
        db.query(Reservation)
        .filter(Reservation.id == reservation_id)
        .with_for_update()
        .first()
    )

    if reservation is None:
        raise HTTPException(
            status_code=404,
            detail="Reservation not found"
        )

    if reservation.status == "COMMITTED":
        return {
            "reservation_id": reservation.id,
            "status": reservation.status,
        }

    if reservation.status != "RESERVED":
        raise HTTPException(
            status_code=400,
            detail="Reservation is not active"
        )

    item = (
        db.query(InventoryItem)
        .filter(InventoryItem.id == reservation.product_id)
        .with_for_update()
        .first()    
    )

    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Inventory item not found"
        )

    if reservation.quantity > item.reserved_quantity:
        raise HTTPException(
            status_code=400,
            detail="Not enough reserved inventory to commit"
        )

    item.reserved_quantity -= reservation.quantity
    item.available_quantity -= reservation.quantity
    reservation.status = "COMMITTED"

    db.commit()
    db.refresh(reservation)

    return {
        "reservation_id": reservation.id,
        "status": reservation.status
    }

@app.post("/items", response_model=InventoryItemResponse, status_code=status.HTTP_201_CREATED)
def create_item(item: InventoryItemRequest, db: Session = Depends(get_db)):
    new_item = InventoryItem(
        id=item.product_id,
        available_quantity=item.quantity,
        reserved_quantity=0,
    )

    try:
        db.add(new_item)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Inventory item already exists")

    db.refresh(new_item)

    return InventoryItemResponse(
        product_id=new_item.id,
        available_quantity=new_item.available_quantity,
        reserved_quantity=new_item.reserved_quantity,
    )


@app.post("/reservations/{reservation_id}/release")
def release_reservation(reservation_id: int, db: Session = Depends(get_db)):
    reservation = (
        db.query(Reservation)
        .filter(Reservation.id == reservation_id)
        .with_for_update()
        .first()
    )

    if reservation is None:
        raise HTTPException(
            status_code=404,
            detail="Reservation not found"
        )

    if reservation.status == "RELEASED":
        return {
            "reservation_id": reservation.id,
            "status": reservation.status,
        }

    if reservation.status != "RESERVED":
        raise HTTPException(
            status_code=409,
            detail="Only an active reservation can be released"
        )

    item = (
        db.query(InventoryItem)
        .filter(InventoryItem.id == reservation.product_id)
        .with_for_update()
        .first()
    )

    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Inventory item not found"
        )

    item.reserved_quantity -= reservation.quantity
    reservation.status = "RELEASED"

    db.commit()
    db.refresh(reservation)

    return {
        "reservation_id": reservation.id,
        "status": reservation.status
    }


@app.get("/reservations/{reservation_id}")
def get_reservation(
    reservation_id: int,
    db: Session = Depends(get_db),
):
    reservation = db.get(Reservation, reservation_id)

    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reservation not found",
        )

    return {
        "reservation_id": reservation.id,
        "order_id": reservation.order_id,
        "status": reservation.status,
    }




