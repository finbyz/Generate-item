from erpnext.stock.doctype.item.item import Item


class CustomItem(Item):
	def add_price(self, price_list=None):
		"""Do not create an Item Price from Standard Selling Rate on Item creation.

		ERPNext calls this only from Item.after_insert. Returning False also
		skips the "Item Price created" message there. The rest of
		after_insert (opening stock etc.) runs as usual.
		"""
		return False
