package com.example.fitch;

import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.TextView;
import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;
import java.util.List;
public class AdaptWardrobe extends RecyclerView.Adapter<AdaptWardrobe.ViewHolder> {

    public interface OnItemListener {
        void onEditClick(ClothingItem item);
        void onDeleteClick(ClothingItem item);
    }
    private List<ClothingItem> wardrobeItems;
    private OnItemListener listener;


    public AdaptWardrobe(List<ClothingItem> wardrobeItems, OnItemListener listener) {
        this.wardrobeItems = wardrobeItems;
        this.listener = listener;
    }

    @NonNull
    @Override
    public ViewHolder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        View view = LayoutInflater.from(parent.getContext()).inflate(R.layout.item_wardrobe_card, parent, false);
        return new ViewHolder(view);
    }

    @Override
    public void onBindViewHolder(@NonNull ViewHolder holder, int position) {
        ClothingItem item = wardrobeItems.get(position);
        holder.txtName.setText(item.getItemName());
        holder.txtCategory.setText(item.getCategory());

        if (item.getImageUri() != null && !item.getImageUri().isEmpty()) {
            android.graphics.Bitmap bitmap = android.graphics.BitmapFactory.decodeFile(item.getImageUri());
            holder.imgItem.setImageBitmap(bitmap);
        } else {
            holder.imgItem.setImageResource(R.mipmap.camera_icon);
        }

        holder.btnEdit.setOnClickListener(v -> {
            if (listener != null) {
                listener.onEditClick(item);
            }
        });

        holder.btnDelete.setOnClickListener(v -> {
            if (listener != null) {
                listener.onDeleteClick(item);
            }
        });
    }

    @Override
    public int getItemCount() {
        return wardrobeItems.size();
    }

    public static class ViewHolder extends RecyclerView.ViewHolder {
        TextView txtName;
        TextView txtCategory;
        ImageView imgItem;
        ImageView btnEdit;
        ImageView btnDelete;


        public ViewHolder(@NonNull View itemView) {
            super(itemView);
            txtName = itemView.findViewById(R.id.itemName);
            txtCategory = itemView.findViewById(R.id.category);
            imgItem = itemView.findViewById(R.id.imageItem);
            btnEdit = itemView.findViewById(R.id.btnEditItem);
            btnDelete = itemView.findViewById(R.id.btnDeleteItem);
        }
    }
}
